import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models.tables.databaseTables import DEFAULT_ADMIN_USER_CODE, Sys_User
from app.utils.config import settings

with patch.object(settings, "INITIALIZE_DB", False):
    from app.api.system.systemApi import router
    from app.repositories import systemRepo
    from app.utils.auth import create_access_token, get_password_hash


HOME_ENTRIES = {
    "chat": "AI 对话",
    "ai-search": "AI 搜索",
    "search": "智能制造新闻搜索",
    "articles": "新增文章",
    "database": "历史数据查询",
    "knowledge": "知识库",
    "mail": "发送邮件",
    "demo": "机器学习演示",
    "knowledge-prototype": "知识库原型",
}


class SystemPermissionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        self.addCleanup(self.engine.dispose)
        SQLModel.metadata.create_all(
            self.engine,
            tables=[
                SQLModel.metadata.tables["sys_user"],
                SQLModel.metadata.tables["sys_user_permission"],
            ],
        )
        self.enterContext(patch.object(systemRepo, "engine", self.engine))
        self.enterContext(patch.object(settings, "JWT_SECRET_KEY", "test-signing-key-not-for-production"))
        admin_id = uuid4()
        self.enterContext(patch.object(settings, "SYSTEM_ADMIN_USER_ID", admin_id))
        with Session(self.engine) as session:
            session.add_all(
                [
                    Sys_User(
                        id=admin_id, user_code=DEFAULT_ADMIN_USER_CODE, user_name="admin", password="unused"
                    ),
                    Sys_User(
                        user_code="worker", user_name="工号示例", password="unused"
                    ),
                    Sys_User(
                        user_code="disabled", user_name="停用账号", password="unused", del_flag=True
                    ),
                ]
            )
            session.commit()
        app = FastAPI()
        app.include_router(router)
        self.client = self.enterContext(TestClient(app))
        self.admin = self.auth_headers(DEFAULT_ADMIN_USER_CODE)
        self.worker = self.auth_headers("worker")
        self.catalog = "/system/permission-catalog"
        self.mine = "/system/users/me/permissions"
        self.target = "/system/user-permissions?user_code=worker"

    @staticmethod
    def auth_headers(user_code: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token({'sub': user_code})}"}

    def test_catalog_and_grant_management_require_admin(self):
        self.assertEqual(self.client.get(self.mine).status_code, 401)
        self.assertEqual(self.client.get(self.catalog, headers=self.worker).status_code, 403)
        self.assertEqual(self.client.get(self.target, headers=self.worker).status_code, 403)
        update = self.client.put(self.target, headers=self.worker, json={"permission_keys": []})
        self.assertEqual(update.status_code, 403)
        self.assertEqual(
            self.client.get(self.mine, headers=self.auth_headers("disabled")).status_code, 403
        )

        catalog = self.client.get(self.catalog, headers=self.admin)
        self.assertEqual(catalog.status_code, 200, catalog.text)
        pages = catalog.json()
        self.assertEqual(
            pages.pop("admin"),
            {
                "key": "admin.view",
                "label": "管理后台",
                "granted_by_default": False,
                "admin_only": True,
                "controls": {},
            },
        )
        self.assertEqual({name: page["label"] for name, page in pages.items()}, HOME_ENTRIES)
        for name, page in pages.items():
            with self.subTest(page=name):
                self.assertEqual(page["key"], f"{name}.view")
                self.assertTrue(page["granted_by_default"])
        self.assertEqual(
            pages["knowledge"]["controls"],
            {
                "upload": {
                    "key": "knowledge.upload",
                    "label": "上传文件",
                    "granted_by_default": True,
                },
            },
        )
        self.assertEqual(self.client.put(self.catalog, headers=self.admin, json={}).status_code, 405)

    def test_reserved_code_does_not_grant_admin_without_matching_uuid(self):
        for configured_id in (None, uuid4()):
            with self.subTest(configured_id=configured_id), patch.object(
                settings, "SYSTEM_ADMIN_USER_ID", configured_id
            ):
                self.assertEqual(self.client.get(self.catalog, headers=self.admin).status_code, 403)
                update = self.client.put(self.target, headers=self.admin, json={"permission_keys": []})
                self.assertEqual(update.status_code, 403)
                response = self.client.get(self.mine, headers=self.admin)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertFalse(response.json()["is_admin"])
                self.assertFalse(response.json()["pages"]["admin"]["visible"])

    def test_grant_management_accepts_slash_and_empty_user_codes(self):
        endpoint = "/system/user-permissions"
        self.assertEqual(self.client.get(endpoint, headers=self.admin).status_code, 422)
        for user_code in ("team/42", ""):
            with Session(self.engine) as session:
                session.add(Sys_User(user_code=user_code, user_name="legacy", password="unused"))
                session.commit()
            with self.subTest(user_code=user_code):
                params = {"user_code": user_code}
                grants = self.client.get(endpoint, headers=self.admin, params=params)
                self.assertEqual(grants.status_code, 200, grants.text)
                self.assertEqual(grants.json()["mode"], "default")
                update = self.client.put(
                    endpoint, headers=self.admin, params=params, json={"permission_keys": []}
                )
                self.assertEqual(update.status_code, 200, update.text)
                saved_grants = self.client.get(endpoint, headers=self.admin, params=params)
                self.assertEqual(saved_grants.json(), {"mode": "custom", "permission_keys": []})

    def test_defaults_and_replacement_take_effect_with_same_token(self):
        grants = self.client.get(self.target, headers=self.admin)
        self.assertEqual(
            grants.json(),
            {
                "mode": "default",
                "permission_keys": sorted(["knowledge.upload", *(f"{name}.view" for name in HOME_ENTRIES)]),
            },
        )
        defaults = self.client.get(self.mine, headers=self.worker).json()
        self.assertFalse(defaults["is_admin"])
        self.assertEqual(set(defaults["pages"]), {*HOME_ENTRIES, "admin"})
        self.assertEqual(
            {name for name, page in defaults["pages"].items() if page["visible"]}, set(HOME_ENTRIES)
        )
        self.assertTrue(defaults["pages"]["knowledge"]["controls"]["upload"])

        for keys in (
            ["knowledge.view"],
            ["ai-search.view", "knowledge-prototype.view", "knowledge.upload", "knowledge.upload"],
            [],
        ):
            with self.subTest(keys=keys):
                result = self.client.put(self.target, headers=self.admin, json={"permission_keys": keys})
                self.assertEqual(result.status_code, 200, result.text)
                expected_grants = {"mode": "custom", "permission_keys": sorted(set(keys))}
                self.assertEqual(result.json(), expected_grants)
                self.assertEqual(self.client.get(self.target, headers=self.admin).json(), expected_grants)
                pages = self.client.get(self.mine, headers=self.worker).json()["pages"]
                self.assertEqual(
                    {f"{name}.view" for name, page in pages.items() if page["visible"]},
                    {key for key in keys if key.endswith(".view")},
                )
                self.assertFalse(pages["knowledge"]["controls"]["upload"])

    def test_invalid_key_does_not_replace_grants_and_admin_is_not_editable(self):
        update = self.client.put(self.target, headers=self.admin, json={"permission_keys": []})
        self.assertEqual(update.status_code, 200, update.text)
        result = self.client.put(
            self.target, headers=self.admin, json={"permission_keys": ["knowledge.unknown"]}
        )
        self.assertEqual(result.status_code, 422)
        self.assertIn("knowledge.unknown", result.json()["detail"])
        self.assertEqual(
            self.client.get(self.target, headers=self.admin).json(),
            {"mode": "custom", "permission_keys": []},
        )

        admin_target = f"/system/user-permissions?user_code={DEFAULT_ADMIN_USER_CODE}"
        result = self.client.put(admin_target, headers=self.admin, json={"permission_keys": []})
        self.assertEqual(result.status_code, 409)
        admin_grants = self.client.get(admin_target, headers=self.admin).json()
        self.assertEqual(admin_grants["mode"], "administrator")
        self.assertIn("admin.view", admin_grants["permission_keys"])
        admin_permissions = self.client.get(self.mine, headers=self.admin).json()
        self.assertTrue(admin_permissions["is_admin"])
        self.assertEqual(set(admin_permissions["pages"]), {*HOME_ENTRIES, "admin"})
        self.assertTrue(all(page["visible"] for page in admin_permissions["pages"].values()))
        self.assertTrue(admin_permissions["pages"]["knowledge"]["controls"]["upload"])
        self.assertEqual(
            self.client.get("/system/user-permissions?user_code=missing", headers=self.admin).status_code, 404
        )

    def test_admin_page_cannot_be_granted_to_another_user(self):
        response = self.client.put(
            self.target, headers=self.admin, json={"permission_keys": ["admin.view"]}
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("admin.view", response.json()["detail"])
        self.assertEqual(self.client.get(self.target, headers=self.admin).json()["mode"], "default")

        worker = systemRepo.select_by_user_code("worker")
        assert worker is not None
        self.assertTrue(
            systemRepo.replace_user_permission_keys(worker.id, ["admin.view", "chat.view"])
        )
        grants = self.client.get(self.target, headers=self.admin).json()
        self.assertEqual(grants, {"mode": "custom", "permission_keys": ["chat.view"]})
        permissions = self.client.get(self.mine, headers=self.worker).json()
        self.assertEqual(permissions["pages"]["admin"], {"visible": False, "controls": {}})
        self.assertTrue(permissions["pages"]["chat"]["visible"])

    def test_token_subject_uses_only_user_code_while_login_accepts_user_name(self):
        password = "test-password"
        with Session(self.engine) as session:
            session.add(
                Sys_User(
                    user_code="reader",
                    user_name="reader-alias",
                    password=get_password_hash(password),
                )
            )
            session.commit()
        login = self.client.post("/system/token", data={"username": "reader-alias", "password": password})
        self.assertEqual(login.status_code, 200, login.text)
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        self.assertEqual(self.client.get("/system/users/me", headers=headers).json()["user_code"], "reader")
        self.assertEqual(
            self.client.get(self.mine, headers=self.auth_headers("reader-alias")).status_code, 401
        )

    def test_public_registration_cannot_claim_reserved_user_code(self):
        with Session(self.engine) as session:
            admin = session.exec(
                select(Sys_User).where(Sys_User.user_code == DEFAULT_ADMIN_USER_CODE)
            ).one()
            session.delete(admin)
            session.commit()
        result = self.client.post(
            "/system/users/register",
            json={"user_code": DEFAULT_ADMIN_USER_CODE, "user_name": "someone", "password": "test"},
        )
        self.assertEqual(result.status_code, 400)
        self.assertEqual(result.json()["detail"], "该用户编号由系统保留")

    def test_public_user_list_includes_registered_and_disabled_users_without_private_fields(self):
        registered = self.client.post(
            "/system/users/register",
            json={
                "user_code": "new",
                "user_name": "新成员",
                "password": "test-password",
                "email": "new@example.test",
                "phone": "123456",
            },
        )
        self.assertEqual(registered.status_code, 200, registered.text)
        self.assertEqual(registered.json()["email"], "new@example.test")
        self.assertNotIn("password", registered.json())

        response = self.client.get("/system/users")
        self.assertEqual(response.status_code, 200, response.text)
        users = response.json()
        self.assertEqual(
            [user["user_code"] for user in users], [DEFAULT_ADMIN_USER_CODE, "disabled", "new", "worker"]
        )
        for user in users:
            self.assertEqual(set(user), {"user_code", "user_name", "del_flag"})
        self.assertTrue(users[1]["del_flag"])
        self.assertEqual(users[2], {"user_code": "new", "user_name": "新成员", "del_flag": False})

    def test_duplicate_user_code_is_rejected_by_database_and_registration_api(self):
        with Session(self.engine) as session:
            session.add(Sys_User(user_code="worker", user_name="duplicate", password="unused"))
            with self.assertRaises(IntegrityError):
                session.commit()
        response = self.client.post(
            "/system/users/register",
            json={"user_code": "worker", "user_name": "duplicate", "password": "test"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "用户编号已存在")

    def test_legacy_duplicate_codes_cannot_login_even_with_correct_credentials(self):
        password = "test-password"
        password_hash = get_password_hash(password)
        with Session(self.engine) as session:
            session.execute(text("DROP INDEX uq_sys_user_user_code"))
            session.add_all(
                [
                    Sys_User(user_code="duplicate", user_name=alias, password=password_hash)
                    for alias in ("legacy-one", "legacy-two")
                ]
            )
            session.commit()
        for login_name in ("duplicate", "legacy-one", "legacy-two"):
            with self.subTest(login_name=login_name):
                response = self.client.post(
                    "/system/token", data={"username": login_name, "password": password}
                )
                self.assertEqual(response.status_code, 401, response.text)

from app.models.system import (
    EffectivePagePermissions,
    EffectiveUserPermissions,
    PermissionItem,
    PermissionPage,
    UserPermissionGrants,
)
from app.models.tables.databaseTables import Sys_User
from app.repositories import systemRepo
from app.utils.auth import is_system_admin

PERMISSION_CATALOG: dict[str, PermissionPage] = {
    "chat": PermissionPage(key="chat.view", label="AI 对话", granted_by_default=True, controls={}),
    "ai-search": PermissionPage(
        key="ai-search.view", label="AI 搜索", granted_by_default=True, controls={}
    ),
    "search": PermissionPage(
        key="search.view", label="智能制造新闻搜索", granted_by_default=True, controls={}
    ),
    "articles": PermissionPage(
        key="articles.view", label="新增文章", granted_by_default=True, controls={}
    ),
    "database": PermissionPage(
        key="database.view", label="历史数据查询", granted_by_default=True, controls={}
    ),
    "knowledge": PermissionPage(
        key="knowledge.view",
        label="知识库",
        granted_by_default=True,
        controls={
            "upload": PermissionItem(
                key="knowledge.upload",
                label="上传文件",
                granted_by_default=True,
            ),
        },
    ),
    "mail": PermissionPage(key="mail.view", label="发送邮件", granted_by_default=True, controls={}),
    "demo": PermissionPage(
        key="demo.view", label="机器学习演示", granted_by_default=True, controls={}
    ),
    "knowledge-prototype": PermissionPage(
        key="knowledge-prototype.view", label="知识库原型", granted_by_default=True, controls={}
    ),
    "admin": PermissionPage(key="admin.view", label="管理后台", admin_only=True, controls={}),
}

_ITEMS = tuple(
    (item, page.admin_only)
    for page in PERMISSION_CATALOG.values()
    for item in (page, *page.controls.values())
)
_ALL_KEYS = frozenset(item.key for item, _ in _ITEMS)
GRANTABLE_PERMISSION_KEYS = frozenset(item.key for item, admin_only in _ITEMS if not admin_only)
_DEFAULT_KEYS = frozenset(
    item.key for item, admin_only in _ITEMS if not admin_only and item.granted_by_default
)


def get_user_permission_grants(user: Sys_User) -> UserPermissionGrants:
    if is_system_admin(user):
        return UserPermissionGrants(mode="administrator", permission_keys=sorted(_ALL_KEYS))
    saved_keys = systemRepo.select_user_permission_keys(user.id)
    if saved_keys is None:
        return UserPermissionGrants(mode="default", permission_keys=sorted(_DEFAULT_KEYS))
    return UserPermissionGrants(
        mode="custom",
        permission_keys=sorted(GRANTABLE_PERMISSION_KEYS.intersection(saved_keys)),
    )


def get_effective_user_permissions(user: Sys_User) -> EffectiveUserPermissions:
    grants = get_user_permission_grants(user)
    is_admin = grants.mode == "administrator"
    keys = set(grants.permission_keys)
    pages: dict[str, EffectivePagePermissions] = {}
    for page_name, page in PERMISSION_CATALOG.items():
        visible = is_admin if page.admin_only else page.key in keys
        pages[page_name] = EffectivePagePermissions(
            visible=visible,
            controls={
                control_name: visible and item.key in keys
                for control_name, item in page.controls.items()
            },
        )
    return EffectiveUserPermissions(is_admin=is_admin, pages=pages)

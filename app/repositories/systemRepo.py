from uuid import UUID

from psycopg.errors import UniqueViolation
from pwdlib import PasswordHash
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, or_, select

from app.models.system import NewUserBody, UserListItem
from app.models.tables.databaseTables import (
    DEFAULT_ADMIN_USER_CODE,
    SYS_USER_CODE_UNIQUE_INDEX,
    Sys_User,
    Sys_User_Permission,
)
from app.utils.database import engine


def insert_sys_user(new_user_body: NewUserBody):
    if new_user_body.user_code == DEFAULT_ADMIN_USER_CODE:
        raise ValueError("该用户编号由系统保留")
    with Session(engine) as session:
        existing_user = session.exec(
            select(Sys_User).where(Sys_User.user_code == new_user_body.user_code)
        ).first()
        if existing_user:
            raise ValueError("用户编号已存在")
        password_hash = PasswordHash.recommended().hash(new_user_body.password)
        new_user = Sys_User(
            user_code=new_user_body.user_code,
            user_name=new_user_body.user_name,
            password=password_hash,
            email=new_user_body.email,
            phone=new_user_body.phone,
        )
        session.add(new_user)
        try:
            session.commit()
        except IntegrityError as error:
            cause = error.orig
            if (
                isinstance(cause, UniqueViolation)
                and cause.diag.constraint_name == SYS_USER_CODE_UNIQUE_INDEX
            ):
                raise ValueError("用户编号已存在") from error
            raise
        session.refresh(new_user)
        return new_user


def select_by_user(user_: str) -> Sys_User | None:
    with Session(engine) as session:
        user = session.exec(
            select(Sys_User).where(or_(Sys_User.user_code == user_, Sys_User.user_name == user_))
        ).first()
        return user


def select_by_user_code(user_code: str) -> Sys_User | None:
    with Session(engine) as session:
        users = session.exec(select(Sys_User).where(Sys_User.user_code == user_code).limit(2)).all()
        return users[0] if len(users) == 1 else None


def list_users() -> list[UserListItem]:
    with Session(engine) as session:
        rows = session.exec(
            select(Sys_User.user_code, Sys_User.user_name, Sys_User.del_flag)
            .order_by(Sys_User.user_code)
        )
        return [
            UserListItem(user_code=user_code, user_name=user_name, del_flag=del_flag)
            for user_code, user_name, del_flag in rows
        ]


def select_user_permission_keys(user_id: UUID) -> list[str] | None:
    with Session(engine) as session:
        grants = session.get(Sys_User_Permission, user_id)
        return grants.permission_keys if grants is not None else None


def replace_user_permission_keys(user_id: UUID, permission_keys: list[str]) -> bool:
    with Session(engine) as session:
        # 先锁定用户行，避免并发首次授权时重复插入。
        if session.get(Sys_User, user_id, with_for_update=True) is None:
            return False
        grants = session.get(Sys_User_Permission, user_id)
        if grants is None:
            grants = Sys_User_Permission(user_id=user_id, permission_keys=permission_keys)
        else:
            grants.permission_keys = permission_keys
        session.add(grants)
        session.commit()
        return True

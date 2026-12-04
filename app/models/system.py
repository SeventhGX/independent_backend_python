from typing import Literal

from pydantic import BaseModel, ConfigDict


class NewUserBody(BaseModel):
    user_code: str
    user_name: str
    password: str
    email: str | None = None
    phone: str | None = None


class UserListItem(BaseModel):
    user_code: str
    user_name: str
    del_flag: bool = False


class UserInfo(UserListItem):
    """对外暴露的用户信息（不含密码哈希）"""

    email: str | None = None
    phone: str | None = None


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    user_code: str


class PermissionItem(BaseModel):
    key: str
    label: str
    granted_by_default: bool = False


class PermissionPage(PermissionItem):
    controls: dict[str, PermissionItem]
    admin_only: bool = False


class ReplaceUserPermissions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permission_keys: list[str]


class UserPermissionGrants(BaseModel):
    mode: Literal["default", "custom", "administrator"]
    permission_keys: list[str]


class EffectivePagePermissions(BaseModel):
    visible: bool
    controls: dict[str, bool]


class EffectiveUserPermissions(BaseModel):
    is_admin: bool
    pages: dict[str, EffectivePagePermissions]

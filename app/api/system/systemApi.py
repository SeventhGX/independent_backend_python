from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from app.models.system import (
    EffectiveUserPermissions,
    NewUserBody,
    PermissionPage,
    ReplaceUserPermissions,
    Token,
    UserInfo,
    UserListItem,
    UserPermissionGrants,
)
from app.models.tables.databaseTables import Sys_User
from app.repositories import systemRepo
from app.services import systemServ
from app.utils.auth import (
    TokenDep,
    UserDep,
    authenticate_user,
    create_access_token,
    is_system_admin,
    require_system_admin,
    revoke_token,
)
from app.utils.config import settings

router = APIRouter(prefix="/system")


# ---------------------------------------------------------------------------
# 登录
# ---------------------------------------------------------------------------


@router.post("/token", response_model=Token, summary="用户登录获取 Token")
async def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
):
    user = authenticate_user(form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="账号或密码错误",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token = create_access_token(
        data={"sub": user.user_code},
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    return Token(access_token=access_token, token_type="bearer")


# ---------------------------------------------------------------------------
# 当前用户信息
# ---------------------------------------------------------------------------


@router.get("/users/me", response_model=UserInfo, summary="获取当前登录用户信息")
async def read_users_me(current_user: UserDep):
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="当前用户未登陆或登陆状态已过期，请重新登录。",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return UserInfo(
        user_code=current_user.user_code,
        user_name=current_user.user_name,
        email=current_user.email,
        phone=current_user.phone,
        del_flag=current_user.del_flag,
    )


# ---------------------------------------------------------------------------
# 前端功能权限
# ---------------------------------------------------------------------------


@router.get(
    "/permission-catalog",
    response_model=dict[str, PermissionPage],
    dependencies=[Depends(require_system_admin)],
    summary="获取前端功能权限目录",
)
def read_permission_catalog():
    return systemServ.PERMISSION_CATALOG


@router.get(
    "/users/me/permissions",
    response_model=EffectiveUserPermissions,
    summary="获取当前用户的生效前端权限",
)
def read_my_permissions(current_user: UserDep):
    return systemServ.get_effective_user_permissions(current_user)


def get_permission_target(user_code: str) -> Sys_User:
    user = systemRepo.select_by_user_code(user_code)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到唯一的用户编号")
    return user


@router.get(
    "/user-permissions",
    response_model=UserPermissionGrants,
    dependencies=[Depends(require_system_admin)],
    summary="按用户编号查询前端授权",
)
def read_user_permissions(user_code: str):
    return systemServ.get_user_permission_grants(get_permission_target(user_code))


@router.put(
    "/user-permissions",
    response_model=UserPermissionGrants,
    dependencies=[Depends(require_system_admin)],
    summary="按用户编号全量替换前端授权",
)
def replace_user_permissions(user_code: str, body: ReplaceUserPermissions):
    user = get_permission_target(user_code)
    if is_system_admin(user):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="管理员权限不可修改")
    requested_keys = set(body.permission_keys)
    invalid_keys = requested_keys - systemServ.GRANTABLE_PERMISSION_KEYS
    if invalid_keys:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"未知或不可分配的权限键：{', '.join(sorted(invalid_keys))}",
        )
    permission_keys = sorted(requested_keys)
    if not systemRepo.replace_user_permission_keys(user.id, permission_keys):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    return UserPermissionGrants(mode="custom", permission_keys=permission_keys)


# ---------------------------------------------------------------------------
# 注销
# ---------------------------------------------------------------------------


@router.post("/logout", summary="用户注销登录")
async def logout(user_and_token: TokenDep):
    _, token = user_and_token
    payload = jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )
    jti: str | None = payload.get("jti")
    exp_ts = payload.get("exp")
    if not jti or not exp_ts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token 格式无效，请重新登录后再注销。",
        )
    exp_dt = datetime.fromtimestamp(exp_ts, tz=UTC)
    revoke_token(jti, exp_dt)
    return {"code": 200, "message": "注销成功"}


# ---------------------------------------------------------------------------
# 用户列表与注册（无需登录）
# ---------------------------------------------------------------------------


@router.get("/users", response_model=list[UserListItem], summary="获取所有用户的基本信息")
def list_users() -> list[UserListItem]:
    return systemRepo.list_users()


@router.post("/users/register", response_model=UserInfo, summary="注册新用户")
async def register_user(new_user_body: NewUserBody):
    # systemRepo.insert_sys_user 内部已处理密码哈希，直接传入明文密码即可
    try:
        user = systemRepo.insert_sys_user(new_user_body)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    return UserInfo(
        user_code=user.user_code,
        user_name=user.user_name,
        email=user.email,
        phone=user.phone,
        del_flag=user.del_flag,
    )

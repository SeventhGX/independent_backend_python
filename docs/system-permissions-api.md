# 前端功能权限接口

这套接口只控制前端的菜单、路由和控件，不改变现有业务 API 的访问规则。所有接口均需携带 `Authorization: Bearer <access_token>`；管理接口只允许系统内置管理员调用。

| 方法 | 路径 | 调用者 | 作用 |
| --- | --- | --- | --- |
| `GET` | `/system/permission-catalog` | 管理员 | 读取代码中定义的只读目录 |
| `GET` | `/system/user-permissions?user_code=...` | 管理员 | 读取指定用户的授权，用于回显 |
| `PUT` | `/system/user-permissions?user_code=...` | 管理员 | 全量替换指定用户的授权 |
| `GET` | `/system/users/me/permissions` | 已登录用户 | 获取自己的生效权限 |

`user_code` 是必填查询参数，传用户编号而不是用户名或数据库 UUID。请使用客户端的查询参数编码，例如含 `/` 的编号 `team/42` 可传 `?user_code=team%2F42`，已有空编号可传 `?user_code=`。登录用户可以通过现有的 `GET /system/users/me` 查看自己的编号。

## 只读目录

目录随代码发布，维护位置为 [systemServ.py](../app/services/systemServ.py)。每个页面和控件使用全局唯一且稳定的 `key`；不要把已下线的键用于不同功能。服务端不会接受目录之外的键；目录移除的键不会再生效或出现在管理页面的回显中。

```json
{
  "knowledge": {
    "key": "knowledge.view",
    "label": "知识库",
    "granted_by_default": true,
    "controls": {
      "upload": {
        "key": "knowledge.upload",
        "label": "上传文件",
        "granted_by_default": true
      }
    }
  }
}
```

上面只展示了知识库一项。目录包含主页的 9 个应用入口，页面标识与前端路径去掉前导 `/` 后一致：

| 前端路径 | 应用入口 | 页面权限键 |
| --- | --- | --- |
| `/chat` | AI 对话 | `chat.view` |
| `/ai-search` | AI 搜索 | `ai-search.view` |
| `/search` | 智能制造新闻搜索 | `search.view` |
| `/articles` | 新增文章 | `articles.view` |
| `/database` | 历史数据查询 | `database.view` |
| `/knowledge` | 知识库 | `knowledge.view` |
| `/mail` | 发送邮件 | `mail.view` |
| `/demo` | 机器学习演示 | `demo.view` |
| `/knowledge-prototype` | 知识库原型 | `knowledge-prototype.view` |

这 9 个入口及知识库上传按钮对尚未配置授权的普通用户保持开放。后续新增项目默认不开放，除非代码显式设置 `granted_by_default`；显式授权过的用户不会自动继承新的默认项。

## 管理用户授权

`PUT` 请求示例（允许进入知识库，但不显示上传按钮）：

```json
{"permission_keys": ["knowledge.view"]}
```

`GET` 和 `PUT` 返回同一结构：

```json
{"mode": "custom", "permission_keys": ["knowledge.view"]}
```

- `default`：管理员未保存过配置，返回当前目录的默认授权。
- `custom`：管理员已保存的授权。`{"permission_keys":[]}` 表示显式清空，不会恢复默认授权。
- `administrator`：部署时确认并绑定的内置管理员拥有目录中的全部权限，不可编辑。未配置管理员 UUID 时，任何账号都不能调用管理接口。

未登录返回 `401`，停用账号或普通用户调用管理接口返回 `403`，无法按用户编号唯一找到目标时返回 `404`，尝试修改内置管理员权限返回 `409`，未知权限键返回 `422`。

## 获取生效权限

`GET /system/users/me/permissions` 返回目录中所有页面的生效权限，以下仅展示 `knowledge` 项：

```json
{
  "is_admin": false,
  "pages": {
    "knowledge": {
      "visible": true,
      "controls": {"upload": false}
    }
  }
}
```

前端对已接入的菜单和路由检查 `visible`，对控件检查对应的布尔值。页面关闭时，即使授权中包含页内控件的键，该控件仍为 `false`。已接入的页面或控件缺项时按关闭处理，未接入的页面不受影响。管理入口可根据 `is_admin` 显示。授权更新后前端重新请求此接口即可生效，无需重新登录。

## 部署

### 升级已有数据库

在启用新接口前，先检查 PostgreSQL 中是否存在重复编号：

```sql
SELECT user_code, count(*)
FROM sys_user
GROUP BY user_code
HAVING count(*) > 1;
```

若有结果，先由运维核实账号归属，为冲突账号分配不同的编号，不要按顺序自动删除或合并。涉及编号变更时，让相关用户重新登录；旧 Token 使用原编号，若该编号仍归属其他账号，应在恢复服务前轮换 JWT 签名密钥使旧 Token 失效。处理完重复后，执行：

```sql
CREATE UNIQUE INDEX IF NOT EXISTS uq_sys_user_user_code ON sys_user (user_code);
```

新的用户表随数据库初始化创建该唯一索引；已有用户表即使启用 `INITIALIZE_DB`，也需要单独执行上述 SQL。

启用 `INITIALIZE_DB` 的环境会自动创建 `sys_user_permission` 表。不启用自动初始化的已有环境，用更新后的后端代码和部署数据库配置执行一次：

```sh
INITIALIZE_DB=false uv run python -c \
  'from sqlmodel import SQLModel; from app.utils.database import engine; SQLModel.metadata.tables["sys_user_permission"].create(engine, checkfirst=True)'
```

使用 Docker Compose 时，在更新后的 `app` 容器执行：

```sh
docker compose exec -e INITIALIZE_DB=false app python -c \
  'from sqlmodel import SQLModel; from app.utils.database import engine; SQLModel.metadata.tables["sys_user_permission"].create(engine, checkfirst=True)'
```

这两个建表命令只创建权限表，不改动已有用户表，也不需要给兼容默认权限补录数据。

### 绑定管理员

在可信的数据库管理环境中核验内置管理员账号的归属，确认已设置非默认密码，再将该记录的 `sys_user.id`（UUID）填入服务的 `SYSTEM_ADMIN_USER_ID` 环境变量并重启应用。`sys_user.user_code` 必须仍是保留编号；仅凭编号或用户名不能确认账号归属。若保留编号被其他历史账号占用，先由运维修正数据并核验管理员账号，不要把该历史账号的 UUID 填入配置。未设置该变量时，普通用户仍可读取自己的权限，管理接口不会开放。

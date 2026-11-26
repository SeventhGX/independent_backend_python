# 通用 AI 搜索

所有接口均要求 `Authorization: Bearer <access_token>`，前缀为 `/search/v1`。
有请求体时发送 `Content-Type: application/json`。普通 JSON 成功响应统一包含 `code`、`message` 和 `data`；SSE 事件不使用这层包装。新闻搜索接口不变。

## 搜索与筛选

**请求：** `POST /search/v1/search`

```json
{
  "question": "有哪些关于钠离子电池寿命的新研究？",
  "options": {
    "after": "2026-01-01",
    "before": "2026-11-01",
    "languages": ["zh", "en"],
    "count": 5,
    "need_content": false
  }
}
```

**响应：** `200 application/json`。以下为虚构数据；实际子查询、结果数量与总结由搜索决定。

```json
{
  "code": 200,
  "message": "success",
  "data": {
    "id": "14fdbd74-19cf-4e18-9043-cd9086cd44be",
    "user_id": "e3c3ef9a-e24e-4215-b0ea-a3f1631b12fc",
    "question": "有哪些关于钠离子电池寿命的新研究？",
    "favorite": false,
    "create_time": "2026-11-26T15:10:00",
    "search_data": {
      "options": {"after":"2026-01-01","before":"2026-11-01","languages":["zh","en"],"count":5,"need_content":false},
      "calls": [{
        "query": "钠离子电池 循环寿命 lang:zh,en after:2026-01-01 before:2026-11-01",
        "ori_question": "有哪些关于钠离子电池寿命的新研究？",
        "count": 5,
        "need_content": false
      }],
      "results": [{
        "id": 1, "title": "钠离子电池循环测试", "url": "https://example.org/battery",
        "snippet": "研究比较了不同温度下的循环表现。",
        "summary": "研究在两个温度下重复循环测试，记录容量变化。",
        "content": ""
      }],
      "summary": "这项研究比较了温度对循环寿命的影响 [1]。"
    },
    "selected_summary": null
  }
}
```

前端需区分两个 ID：`data.id` 是**记录 UUID**，用于详情、收藏、删除及二次总结的 URL；
`data.search_data.results[].id` 是**本条记录内的整数编号**，用于勾选来源和显示引用 `[1]`。不要用数组下标或网页 URL 代替编号。

`options` 可省略。下拉框、开关、日期选择器直接生成对象，不需要用户输入搜索语法。
参考 [DeepSeek 网页搜索与抓取](https://api-docs.deepseek.com/zh-cn/guides/search/)：

| 字段 | 控件或值 | 含义 |
| --- | --- | --- |
| `query` | 可选关键词字符串 | 指定时仅执行这一个查询，保留原始语法，不采用 AI 建议的查询限制 |
| `count` | 1～50，默认 10 | 每个子查询的条数，不是合并后的总数 |
| `ori_question` | 1～128 字 | 默认用原问题（超过 128 字则不传）；显式 `null` 表示不传 |
| `localization` | 地区选项对应的 IP 字符串 | 用于结果本地化；空字符串表示不指定 |
| `need_content` | 布尔开关，默认 false | 是否请求搜索结果附带正文，不保证来源有正文 |
| `after` / `before` | `YYYY-MM-DD` | 发布于指定日期之后／之前；指定任一边界即替换 AI 推断的整段时间 |
| `sites` / `exclude_sites` | 域名数组 | 限定任一站点／排除站点 |
| `languages` | 语言代码数组 | 如 `["zh","en"]` |
| `exclude_words` / `exact_phrases` / `exclude_phrases` | 字符串数组 | 排除关键词／匹配精确短语／排除精确短语 |

显式选项覆盖 AI 推断，同一筛选数组传 `[]` 可清除该项。最终搜索词（含操作符）最多 128 个 Unicode 字符。
每次最多执行 4 个子查询，结果按子查询和上游排名保序，同 URL 只保留第一次出现的结果。
`data` 为已保存的记录：`id`、`user_id`、`question`、`favorite`、`create_time`、
`search_data`、`selected_summary`。`search_data` 内含用户 `options`、实际工具请求 `calls`、
结果数组 `results`（含记录内整数 `id`、`title`、`url`、`snippet` 等）及自动 `summary`。
无结果、导航查询或证据不足时，`summary` 可以为 `null`。

## 二次总结与历史

下表路径相对 `/search/v1`。示例中的 `{id}` 替换为上面搜索响应的记录 UUID。

| 方法与路径 | 行为 |
| --- | --- |
| `POST /history/{id}/summary` | 提交 `{"result_ids":[2,1]}`，逐个 Fetch 所选网页后总结；返回 `result_ids`、`summary` 和因模型输入预算而截取正文的 `truncated_ids`。保存最近一次二次总结，不覆盖自动总结。 |
| `GET /history` | 返回列表项（`id`、`question`、`favorite`、`create_time`）。收藏全部置顶，再取 `max(5, 10 - 收藏数)` 条未收藏记录，每组从新到旧，不足则返回实际条数。 |
| `GET /history/{id}` | 获取完整记录，不重新搜索。 |
| `PATCH /history/{id}/favorite` | `{"favorite":true}` 收藏，`false` 取消。 |
| `DELETE /history/{id}` | 永久删除整条记录。 |

**勾选结果再总结** — `POST /search/v1/history/{id}/summary`

请求体：
```json
{"result_ids":[1]}
```

成功响应：
```json
{"code":200,"message":"success","data":{"result_ids":[1],"summary":"所选网页记录了两个温度下的容量变化 [1]。","truncated_ids":[]}}
```

`truncated_ids: []` 表示本次没有正文因输入预算被截取。此响应的 `data` 会保存为详情里的 `selected_summary`，不会替换 `search_data.summary`。

**历史列表** — `GET /search/v1/history`，无请求体。成功响应示例：

```json
{"code":200,"message":"success","data":[{"id":"14fdbd74-19cf-4e18-9043-cd9086cd44be","question":"有哪些关于钠离子电池寿命的新研究？","favorite":false,"create_time":"2026-11-26T15:10:00"}]}
```

**记录详情** — `GET /search/v1/history/14fdbd74-19cf-4e18-9043-cd9086cd44be`，无请求体。刚完成搜索时，成功响应与上方「搜索与筛选」的完整响应示例相同；再次打开时，`favorite` 和 `selected_summary` 反映最新保存值。

**收藏或取消收藏** — `PATCH /search/v1/history/{id}/favorite`。请求体：

```json
{"favorite":true}
```

成功响应（取消收藏时请求和返回的值均为 `false`）：

```json
{"code":200,"message":"success","data":{"favorite":true}}
```

**删除** — `DELETE /search/v1/history/{id}`，无请求体。成功返回 HTTP 200，有响应体：

```json
{"code":200,"message":"success","data":null}
```

他人的记录与不存在的记录均返回 404。无效参数、空选择或结果编号不属于该记录返回 422。
上游请求或格式错误返回 502，超时 504，未配置密钥返回 503。失败的二次总结不改写已有内容。

例如，提交 `{"result_ids":[99]}`，但该条记录中没有编号 99，会返回 HTTP 422：

```json
{"detail":"所选编号不属于本次搜索"}
```

普通 HTTP 错误读取 `detail`，而不是 `data`；请求体未通过 FastAPI 校验时，`detail` 为错误数组。

## 渐进显示结果（SSE）

搜索和二次总结均支持在 URL 加 `?stream=true`，请求体和登录方式不变；省略时仍返回原 JSON。
前端使用支持读取响应流的 `fetch` 发送 POST，而不是等待 `response.json()` 或使用仅支持 GET 的 `EventSource`。
流类型为 `text/event-stream`。按空行拆帧（一个网络块可能包含半帧或多帧），解析 `data: ` 后的 JSON：

| `type` | UI 行为 |
| --- | --- |
| `progress` | `stage` 为 `planning`、`searching`、`fetching` 或 `summarizing`；搜索和抓取时附从 1 开始的 `index` 和 `total`，抓取另附 `result_id`。 |
| `search_results` | 将 `data` 数组追加到结果列表，每个子查询一次，已跨查询去重。不必等总结。 |
| `delta` | 把 `content` 原样追加到当前总结；没有结果或 AI 判断无需自动总结时，不会发送此事件。 |
| `result` | 已保存成功，`data` 与原 JSON 接口的 `data` 相同；用于确认最终状态，不要重复追加。 |
| `error` | `status` 和 `message` 表示流开始后的错误，不会再有 `result`。已展示的片段不是已保存的总结。 |

流以 `data: [DONE]` 结束；它本身不表示成功。未收到 `result` 就断流应视为未确认完成。
鉴权、请求参数、记录归属及所选编号仍在开流前校验，失败时返回普通 HTTP 错误。

**搜索流示例** — `POST /search/v1/search?stream=true`，请求体 `{"question":"电池测试方法"}`。下面是一条无匹配结果的完整响应；有结果时，`search_results.data` 中的项与上方 JSON 示例一致，随后可能出现总结增量。

```text
data: {"type":"progress","stage":"planning"}

data: {"type":"progress","stage":"searching","index":1,"total":1}

data: {"type":"search_results","data":[]}

data: {"type":"result","data":{"id":"cc564099-1955-425f-a721-f0426c4bb736","user_id":"e3c3ef9a-e24e-4215-b0ea-a3f1631b12fc","question":"电池测试方法","favorite":false,"create_time":"2026-11-26T15:12:00","search_data":{"options":{},"calls":[{"query":"电池 测试方法","ori_question":"电池测试方法"}],"results":[],"summary":null},"selected_summary":null}}

data: [DONE]
```

**二次总结流示例** — `POST /search/v1/history/14fdbd74-19cf-4e18-9043-cd9086cd44be/summary?stream=true`，请求体 `{"result_ids":[1]}`。前端将两次 `delta.content` 拼接显示，最后用 `result.data.summary` 确认最终正文。

```text
data: {"type":"progress","stage":"fetching","index":1,"total":1,"result_id":1}

data: {"type":"progress","stage":"summarizing"}

data: {"type":"delta","content":"所选网页记录了"}

data: {"type":"delta","content":"两个温度下的容量变化 [1]。"}

data: {"type":"result","data":{"result_ids":[1],"summary":"所选网页记录了两个温度下的容量变化 [1]。","truncated_ids":[]}}

data: [DONE]
```

**开流后超时**：HTTP 状态可能已经是 200。若收到以下结尾，应提示失败，而不是把已显示的片段当作已保存结果：

```text
data: {"type":"error","status":504,"message":"DeepSeek 请求超时"}

data: [DONE]
```

## 部署

模型请求使用 `DEEPSEEK_API_KEY`，Search 和 Fetch 使用 `DEEPSEEK_SEARCH_KEY`。
新增表 `search_record`；启用 `INITIALIZE_DB` 时随现有初始化流程建表，否则需在发布前创建此表。

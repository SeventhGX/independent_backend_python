# 通用 AI 搜索

所有接口均要求 `Authorization: Bearer <access_token>`，前缀为 `/search/v1`。
成功响应为 `{"code":200,"message":"success","data":...}`。新闻搜索接口不变。

## 搜索与筛选

`POST /search` 示例（以下路径均相对前缀）：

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

| 方法与路径 | 行为 |
| --- | --- |
| `POST /history/{id}/summary` | 提交 `{"result_ids":[2,1]}`，逐个 Fetch 所选网页后总结；返回 `result_ids`、`summary` 和因模型输入预算而截取正文的 `truncated_ids`。保存最近一次二次总结，不覆盖自动总结。 |
| `GET /history` | 返回列表项（`id`、`question`、`favorite`、`create_time`）。收藏全部置顶，再取 `max(5, 10 - 收藏数)` 条未收藏记录，每组从新到旧，不足则返回实际条数。 |
| `GET /history/{id}` | 获取完整记录，不重新搜索。 |
| `PATCH /history/{id}/favorite` | `{"favorite":true}` 收藏，`false` 取消。 |
| `DELETE /history/{id}` | 永久删除整条记录。 |

他人的记录与不存在的记录均返回 404。无效参数、空选择或结果编号不属于该记录返回 422。
上游请求或格式错误返回 502，超时 504，未配置密钥返回 503。失败的二次总结不改写已有内容。

## 部署

模型请求使用 `DEEPSEEK_API_KEY`，Search 和 Fetch 使用 `DEEPSEEK_SEARCH_KEY`。
新增表 `search_record`；启用 `INITIALIZE_DB` 时随现有初始化流程建表，否则需在发布前创建此表。

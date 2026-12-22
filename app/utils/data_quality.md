# 数据质量评测工具

`app.utils.data_quality` 提供六个独立的同步函数，不依赖数据库、HTTP 接口或模型服务。
每次只调用需要的维度，不隐式调用其他维度。输入为可重复遍历的记录序列
（如 `list[dict]`），每条记录是字段名到值的映射；结果中的行号从 0 开始，
对应传入顺序。调用方负责从文件或数据库加载数据，保留行号与原数据的对应关系。
这些函数不解析表格专用缺失值；如使用 `NaN`、`NaT` 或业务占位符，应先按业务约定
转换为 `None`。比较字段也应转换为支持普通布尔相等比较的值。

| 函数 | 输入与预处理要求 | 评测单元与规则 |
| --- | --- | --- |
| `completeness(records, required_fields)` | 指定非空、无重复的必填字段名序列。缺字段、`None` 和纯空白字符串均视为缺失；`0`、`False` 和空集合不视为缺失。 | 每条记录的每个必填字段；缺失为失败。 |
| `accuracy(records, rules)` | `rules` 是字段名到 `rule(value, record) -> bool` 的非空映射。准备业务规范、有效值域或可信参考数据，必要时预先清洗和统一类型。规则异常向调用方传播，非布尔结果报错。 | 每条记录的每条规则；缺值跳过，其余按规则结果判断。规则合格不等于已证明真实。 |
| `consistency(records, key_fields, value_fields)` | 指定同一对象的非空键字段和待比较字段。键值须可哈希；事先对键、单位、日期格式及同义值做业务认可的标准化；仅比较传入的数据。 | 每个对象、每个字段内的每个值；所有非缺失值相等才通过，否则该组所有值失败。缺键、缺值或没有其他值可比较时跳过。不推断哪个来源正确。 |
| `timeliness(records, event_field, arrival_field, max_age)` | 两个字段分别为事件时间和实际到达时间，值须是带时区的 `datetime`；`max_age` 是非负 `timedelta`。提前解析时间、明确时区并确认两个时间的业务含义。 | 每条记录；到达时间减事件时间在 `[0, max_age]` 内通过，负延迟、超过阈值或时间类型/时区无效为失败，缺失则跳过。 |
| `uniqueness(records, key_fields)` | 指定判断重复的非空业务键字段序列，键值须可哈希；预先约定大小写、空格和业务键口径。 | 每条有完整键的记录；重复组所有记录均失败，缺键跳过。不进行模糊去重，也不自动删除记录。 |
| `traceability(records, source_field="source", changes_field="changes")` | 来源字段为非空字符串；变更字段为非空列表，每个元素为映射，包含非空字符串 `actor`、`action` 和带时区的 `datetime` 类型 `at`。应包含创建及后续变更，并由调用方从可信审计系统获取。 | 每条记录；来源和每个变更项满足结构要求才通过，否则失败。只检查提供的证据结构，不能验证来源真实性或历史是否完整。 |

统一结果为 `Assessment`：`passed`、`failed`、`skipped` 是上述评测单元数量；
`score` 为 `passed / (passed + failed)`，没有可评测单元时为 `None`，并非 100%。
`findings` 仅包含失败和跳过项，分别给出 `row`、`fields`、`status`、`reason`，
不包含原始字段值。空数据返回各计数为 0、分数为 `None`；调用方应同时查看跳过数量，
不要将分数直接视为整批数据质量。不同维度的分母不同，不宜直接比较或合并。

```python
from datetime import datetime, timedelta, timezone
from app.utils.data_quality import accuracy, completeness, timeliness

rows = [{
    "id": 1, "temperature": 23,
    "event_at": datetime(2026, 1, 1, 10, tzinfo=timezone.utc),
    "arrived_at": datetime(2026, 1, 1, 10, 5, tzinfo=timezone.utc),
}]
required = completeness(rows, ["id", "temperature"])
validity = accuracy(rows, {"temperature": lambda value, row: -50 <= value <= 60})
freshness = timeliness(rows, "event_at", "arrived_at", timedelta(minutes=10))
```

### 模型辅助（可选）

传统规则难以处理语义时，调用方可自行使用项目已有模型 API，基于明确的业务标准
和可信证据先生成逐条判断，再通过 `accuracy` 的规则查询判断结果并返回严格的
`bool`。模型结果应保留证据、版本并经过人工抽检；不确定项不应强行转为通过或失败，
应在调用评测前单独隔离并报告。模型调用是可选的，本工具不会自动联网、上传数据、
调用模型或把模型输出当作事实；发送数据前由调用方完成授权、脱敏和合规检查。

# 诊断结果缓存与历史比较 — 协议字段变化

本文档列出“诊断结果缓存与历史比较”功能引入的 WebSocket（JSON-RPC 2.0）协议变化。所有变化均为**向后兼容**的新增可选字段，原有字段语义不变；缓存仅存在于后端进程内（每 URI 最近 10 条），不使用数据库。

## 1. `textDocument/didOpen` / `textDocument/didChange` 响应

`result` 对象在原有字段基础上新增以下可选字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `uri` | string | （原有）文档 URI |
| `diagnostics` | Diagnostic[] | （原有）诊断列表 |
| `dialect` | string? | 本次检查使用的 SQL 方言 |
| `digest` | string? | 文档内容摘要（SHA-256 截断 16 位），用于标识内容版本 |
| `timestamp` | number? | 诊断产生时间（Unix 秒，浮点） |
| `sequence` | number? | 同一 URI 单调递增的检查序号；并发变更时较旧的异步结果不会覆盖较新的结果 |
| `comparison` | object? | 与上一缓存版本的比较结果 |

`comparison` 结构：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `added` | Diagnostic[] | 相对上一版本新增的问题 |
| `resolved` | Diagnostic[] | 相对上一版本已消失的问题 |
| `unchanged` | Diagnostic[] | 两个版本都存在的问题 |

响应示例：

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "result": {
    "uri": "file:///editor.sql",
    "diagnostics": [],
    "dialect": "ansi",
    "digest": "dbc8676ea64ad3c5",
    "timestamp": 1724567890.5,
    "sequence": 2,
    "comparison": {
      "added": [],
      "resolved": [{ "range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 1}}, "severity": 1, "code": "PRS", "source": "sqlfluff", "message": "..." }],
      "unchanged": []
    }
  }
}
```

## 2. 新增方法 `textDocument/diagnosticsHistory`

查询某 URI 缓存的诊断历史（最旧在前，最多 `maxEntries` 条）。

请求参数：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `uri` | string | 文档 URI |

`result` 结构：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `uri` | string | 文档 URI |
| `maxEntries` | number | 每 URI 缓存上限（当前为 10） |
| `entries` | HistoryEntry[] | 历史条目，按版本从旧到新排列 |

`entries[]` 单条结构：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `uri` | string | 文档 URI |
| `dialect` | string | 该版本使用的方言 |
| `digest` | string | 该版本文档内容摘要 |
| `diagnostics` | Diagnostic[] | 该版本诊断列表 |
| `timestamp` | number | 该版本诊断产生时间（Unix 秒） |
| `sequence` | number | 该版本检查序号 |

## 3. `setDialect` 响应

切换方言后会重新检查并写入缓存，`result` 在原有 `success` / `dialect` / `uri` / `diagnostics` 基础上新增 `digest`、`timestamp`、`sequence`、`comparison`（含义同上）。

## 4. 并发与时序约定

- 每次 `didOpen` / `didChange` 触发检查前，后端为该 URI 分配单调递增的 `sequence`。
- 异步检查完成时若发现该 URI 已存在更新的 `sequence`，则丢弃本次过期结果（不写入缓存），响应回退为当前最新缓存状态，保证旧结果绝不覆盖新结果。
- `textDocument/didClose` 会清除该 URI 的缓存历史与序号。

## 5. 前端配套变化（非协议字段）

- `onDiagnostics` 回调新增第三个参数 `meta`（含 `dialect` / `digest` / `timestamp` / `sequence` / `comparison`）。
- 新增客户端方法 `requestDiagnosticsHistory(uri)`。
- 诊断面板显示诊断产生时间、版本号、新增/已消失/仍存在统计及历史版本列表（最近 10 次）。

# 诊断结果缓存与历史比较 — 协议字段变化

本功能在保持现有 JSON-RPC over WebSocket 形式不变的前提下，为诊断结果新增了
**进程内缓存**（每个 URI 保留最近 10 次）与**历史版本比较**能力。所有新增字段均为
**可选**，旧客户端可忽略这些字段而不受影响（向后兼容）。

- 后端：FastAPI + Pydantic，缓存仅存在于进程内存（`deque(maxlen=10)`），不新增数据库。
- 前端：Vue 3 + TypeScript。
- 并发：每次 `didOpen`/`didChange` 在异步 lint 开始前分配单调递增的 `sequence`；
  较旧的异步检查结果无法覆盖较新的结果（缓存与前端 store 双重防护）。

---

## 1. `textDocument/didOpen` / `textDocument/didChange` 响应 `result`

### 变化前

```jsonc
{
  "uri": "file:///editor.sql",
  "diagnostics": [ /* Diagnostic[] */ ]
}
```

### 变化后

```jsonc
{
  "uri": "file:///editor.sql",
  "diagnostics": [ /* Diagnostic[] */ ],

  // —— 以下均为新增可选字段 ——
  "dialect": "ansi",
  "sequence": 12,               // 单调递增的诊断序号（并发排序用）
  "created_at": 1787649317.98,  // 诊断产生时间（Unix 秒，浮点）
  "content_digest": "a1b2c3d4e5f6a7b8", // 文档内容摘要（sha256 前 16 位）
  "comparison": { /* DiagnosticsComparison，见下 */ }
}
```

| 字段 | 类型 | 是否新增 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 否 | 文档 URI（不变） |
| `diagnostics` | Diagnostic[] | 否 | 当前诊断列表（不变） |
| `dialect` | string \| null | **新增** | 本次诊断使用的方言 |
| `sequence` | int \| null | **新增** | 单调递增序号；越大越新，用于并发去旧 |
| `created_at` | float \| null | **新增** | 诊断产生时间（Unix 秒） |
| `content_digest` | string \| null | **新增** | 文档内容摘要（区分内容/方言变体） |
| `comparison` | DiagnosticsComparison \| null | **新增** | 与上一版本的比较结果 |

> 并发说明：当一个较旧的异步 lint 晚于较新的 lint 完成时，缓存会拒绝写入较旧的
> 快照，并在响应中回填**当前最新**的缓存快照，因此 `sequence` 始终为该 URI 已知的最新值。

---

## 2. `DiagnosticsComparison`（新增结构）

当前快照与**上一快照**（同一 URI）的比较，按诊断指纹分桶。

```jsonc
{
  "added":     [ /* Diagnostic[]，本次新增的问题 */ ],
  "removed":   [ /* Diagnostic[]，上一版本存在、本次消失的问题 */ ],
  "persisted": [ /* Diagnostic[]，两版本都存在的问题 */ ],
  "previous_sequence": 11,          // 上一快照的 sequence，可为 null
  "previous_created_at": 1787649301.10, // 上一快照产生时间，可为 null
  "has_previous": true              // 是否存在可比较的上一版本
}
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `added` | Diagnostic[] | 相对上一版本新增的问题 |
| `removed` | Diagnostic[] | 相对上一版本消失的问题 |
| `persisted` | Diagnostic[] | 两版本中都存在的问题 |
| `previous_sequence` | int \| null | 上一快照序号；无历史时为 null |
| `previous_created_at` | float \| null | 上一快照产生时间；无历史时为 null |
| `has_previous` | bool | 无历史版本时为 false，此时全部当前诊断计入 `added` |

**指纹规则**：由 `range`（start/end 行列）、`severity`、`code`、`source`、`message`
组合哈希得到，用于跨版本判定"同一个问题"。

---

## 3. `diagnostics/history`（新增请求方法）

用于查询某 URI 的最近诊断快照（最多 10 条），供前端展示历史时间线。

### 请求

```jsonc
{
  "jsonrpc": "2.0",
  "id": 99,
  "method": "diagnostics/history",
  "params": { "uri": "file:///editor.sql" }
}
```

### 响应 `result`

```jsonc
{
  "uri": "file:///editor.sql",
  "snapshots": [
    {
      "sequence": 10,
      "created_at": 1787649301.10,
      "content_digest": "0f1e2d3c4b5a6978",
      "dialect": "ansi",
      "diagnostic_count": 3
    }
    // …… 按 sequence 从旧到新排列，最多 10 条
  ]
}
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `uri` | string | 查询的文档 URI |
| `snapshots` | DiagnosticsSnapshotSummary[] | 快照摘要列表，按 `sequence` 从旧到新；未知 URI 返回空数组 |

### `DiagnosticsSnapshotSummary`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `sequence` | int | 快照序号 |
| `created_at` | float | 产生时间（Unix 秒） |
| `content_digest` | string | 文档内容摘要 |
| `dialect` | string | 该快照使用的方言 |
| `diagnostic_count` | int | 该快照的问题数量 |

---

## 4. 生命周期与缓存语义

- **写入**：每次 `didOpen`/`didChange` lint 完成后写入一条快照（若非过期）。
- **容量**：每个 URI 最多保留 10 条，超出时淘汰最旧的（`deque(maxlen=10)`）。
- **清理**：`textDocument/didClose` 会清空该 URI 的全部缓存。
- **持久化**：无。缓存仅存在于进程内存，进程重启后清空，不涉及任何数据库。

---

## 5. 兼容性小结

| 变更 | 兼容性影响 |
| --- | --- |
| `didOpen`/`didChange` 响应新增可选字段 | 无破坏；旧客户端忽略即可 |
| 新增 `DiagnosticsComparison` 结构 | 仅作为可选字段出现 |
| 新增 `diagnostics/history` 方法 | 新增方法，不影响既有方法 |
| `sequence` 并发去旧机制 | 服务器侧保障，协议层仅体现为新字段 |

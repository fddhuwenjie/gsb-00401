# 诊断结果缓存与历史比较 —— WebSocket 协议字段变化

本文档描述「诊断结果缓存与历史比较」功能对现有 JSON-RPC over WebSocket 协议的字段变化。所有变化均为**增量式**：原有字段与消息结构保持不变，旧客户端可直接忽略新字段。

- 传输：WebSocket（FastAPI），JSON-RPC 2.0 信封（`jsonrpc` / `id` / `method` / `params` / `result` / `error`）不变
- 缓存：**仅存在于后端进程内存中**，不引入数据库或任何持久化；每个文档 URI 保留最近 **10** 条诊断结果（超出后最旧的自动淘汰）
- 并发：同一 URI 的每次检查分配单调递增的 `version`；较旧异步检查的结果若晚于较新版本到达，会被缓存拒绝，不会覆盖较新结果

---

## 1. 新增 JSON-RPC 方法

### 1.1 `diagnostics/history`（请求 → 响应）

查询指定 URI 的诊断历史，按版本**从新到旧**返回，最多 10 条。

**请求 params：**

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 是 | 文档 URI，如 `file:///editor.sql`（也兼容 `textDocument.uri` 形式） |

**请求示例：**

```json
{
  "jsonrpc": "2.0",
  "id": 7,
  "method": "diagnostics/history",
  "params": { "uri": "file:///editor.sql" }
}
```

**响应 result：**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `uri` | string | 文档 URI |
| `entries` | DiagnosticEntry[] | 诊断条目数组，最新在前；从未检查过的 URI 返回空数组 `[]` |

**响应示例：**

```json
{
  "jsonrpc": "2.0",
  "id": 7,
  "result": {
    "uri": "file:///editor.sql",
    "entries": [
      {
        "uri": "file:///editor.sql",
        "version": 3,
        "dialect": "ansi",
        "contentDigest": "a0a22c9d…13be62c",
        "timestamp": "2026-08-25T10:36:56.338684Z",
        "trigger": "didChange",
        "diagnostics": [],
        "diagnosticCount": 0,
        "comparison": {
          "added": [],
          "removed": [ { "range": { "…": "…" }, "severity": 1, "code": "PRS", "source": "sqlfluff", "message": "…" } ],
          "persisting": [],
          "previousVersion": 2,
          "previousTimestamp": "2026-08-25T10:36:50.123456Z",
          "previousContentDigest": "40d09098…0e8aab2"
        }
      }
    ]
  }
}
```

---

## 2. 既有方法的响应字段变化

以下三个方法的 `result` 在**保留原有字段**（`uri`、`diagnostics`，`setDialect` 另保留 `success`）的基础上，新增缓存元信息字段：

- `textDocument/didOpen`
- `textDocument/didChange`
- `setDialect`

### 2.1 `result` 新增字段

| 字段 | 类型 | 新增/既有 | 说明 |
| --- | --- | --- | --- |
| `uri` | string | 既有 | 文档 URI |
| `diagnostics` | Diagnostic[] | 既有 | 当前版本的诊断数组（LSP 结构不变） |
| `version` | integer，≥1 | **新增** | 该 URI 的单调递增检查版本号；并发场景下用于判断结果新旧 |
| `dialect` | string | **新增** | 产生该结果时使用的 SQL 方言，如 `ansi` / `sparksql` / `hive` |
| `contentDigest` | string(64) | **新增** | 文档内容的 SHA-256 十六进制摘要 |
| `timestamp` | string（ISO 8601，UTC） | **新增** | 诊断产生时间，如 `2026-08-25T10:36:56.338684Z` |
| `trigger` | string | **新增** | 触发来源：`didOpen` / `didChange` / `setDialect` |
| `diagnosticCount` | integer | **新增** | `diagnostics` 长度的冗余字段，便于列表展示 |
| `comparison` | DiagnosticComparison \| 缺省 | **新增** | 与上一版本的比较结果；**该 URI 的首个检查结果无此字段**（无上一版本可比）；lint 失败的瞬态结果也不带此字段 |
| `success` | boolean | 既有（仅 `setDialect`） | 方言切换是否成功 |

> 说明：`textDocument/didClose` 为通知（无 `id`），不产生响应；它会清空该 URI 的内存缓存与版本计数。

### 2.2 `comparison` 对象字段（DiagnosticComparison）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `added` | Diagnostic[] | **新增**问题：当前版本有、上一版本没有的诊断 |
| `removed` | Diagnostic[] | **消失**问题：上一版本有、当前版本已没有的诊断（取自上一版本的诊断对象） |
| `persisting` | Diagnostic[] | **仍存在**问题：两个版本都存在的诊断（取自当前版本的诊断对象） |
| `previousVersion` | integer \| null | 上一版本的 `version`；无上一版本时为 `null` |
| `previousTimestamp` | string(ISO 8601) \| null | 上一版本的诊断产生时间 |
| `previousContentDigest` | string(64) \| null | 上一版本的内容摘要 |

诊断的同一性（用于比较）由以下字段组合判定：`severity` + `code` + `message` + `range.start.line` + `range.start.character`。

---

## 3. 字段变化速查表

| 消息 | 方向 | 变化 |
| --- | --- | --- |
| `textDocument/didOpen` result | 服务端 → 客户端 | 新增 `version`、`dialect`、`contentDigest`、`timestamp`、`trigger`（=`"didOpen"`）、`diagnosticCount`；首个结果无 `comparison` |
| `textDocument/didChange` result | 服务端 → 客户端 | 同上，`trigger`=`"didChange"`；自第二次起带 `comparison` |
| `setDialect` result | 服务端 → 客户端 | 同上，`trigger`=`"setDialect"`；保留既有 `success` |
| `diagnostics/history` | 双向 | **新增方法**，返回 `{ uri, entries: DiagnosticEntry[] }` |
| `textDocument/didClose` | 客户端 → 服务端 | 协议不变；副作用新增：清空该 URI 的缓存历史与版本计数 |
| `textDocument/completion`、其他方法 | — | 无变化 |

---

## 4. 并发与缓存语义

1. **版本单调递增**：每次 `didOpen` / `didChange` / `setDialect` 在发起检查前为该 URI 分配 `version + 1`。
2. **陈旧结果拒绝**：异步 lint 完成后写入缓存时，若发现已有更大版本的结果提交，该陈旧结果被丢弃，接口返回当前最新的已提交条目。
3. **失败不污染缓存**：lint 抛错时返回降级结果（空诊断）但**不写入缓存**，不会成为后续比较的基准。
4. **容量上限**：每个 URI 保留最近 10 条；`didClose` 后全部清空。
5. **进程内存储**：缓存保存在服务进程内存中（`DiagnosticsCache` 单例），服务重启即失效，无数据库、无磁盘 IO。

---

## 5. 前端 TypeScript 类型变化（`src/api/websocket.ts`）

```ts
export interface DiagnosticComparison {
  added: Diagnostic[]
  removed: Diagnostic[]
  persisting: Diagnostic[]
  previousVersion: number | null
  previousTimestamp: string | null
  previousContentDigest: string | null
}

export type DiagnosticsTrigger = 'didOpen' | 'didChange' | 'setDialect'

export interface DiagnosticEntry {
  uri: string
  version: number
  dialect: string
  contentDigest: string
  timestamp: string
  diagnostics: Diagnostic[]
  trigger?: DiagnosticsTrigger | string
  comparison?: DiagnosticComparison
  diagnosticCount?: number
  success?: boolean
}
```

- `WebSocketClient.didOpen()` / `didChange()` / `setDialect()` 的返回类型由 `Promise<void>` 改为 `Promise<DiagnosticEntry>`。
- 新增 `WebSocketClient.requestDiagnosticsHistory(uri): Promise<DiagnosticEntry[]>`。
- 新增客户端回调 `onDiagnosticEntry?: (entry: DiagnosticEntry) => void`；既有 `onDiagnostics(uri, diagnostics)` 回调保持不变。

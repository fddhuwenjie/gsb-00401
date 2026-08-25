/**
 * WebSocket client for LSP communication with reconnection support.
 */

export interface LSPMessage {
  jsonrpc: string
  id?: number | string
  method?: string
  params?: Record<string, unknown>
  result?: unknown
  error?: {
    code: number
    message: string
    data?: unknown
  }
}

export interface Position {
  line: number
  character: number
}

export interface Range {
  start: Position
  end: Position
}

export interface Diagnostic {
  range: Range
  severity: number
  code?: string
  source: string
  message: string
}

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

export interface CompletionItem {
  label: string
  kind: number
  detail?: string
  documentation?: string
  insertText?: string
}

export type ConnectionStatus = 'connecting' | 'connected' | 'disconnected'

export interface WebSocketClientOptions {
  url: string
  reconnectAttempts?: number
  reconnectInterval?: number
  onMessage?: (message: LSPMessage) => void
  onStatusChange?: (status: ConnectionStatus) => void
  onDiagnostics?: (uri: string, diagnostics: Diagnostic[]) => void
  onDiagnosticEntry?: (entry: DiagnosticEntry) => void
  onCompletion?: (items: CompletionItem[]) => void
}

export class WebSocketClient {
  private ws: WebSocket | null = null
  private url: string
  private reconnectAttempts: number
  private reconnectInterval: number
  private currentAttempt = 0
  private messageId = 0
  private pendingRequests: Map<number, {
    resolve: (value: unknown) => void
    reject: (reason: unknown) => void
    uri?: string
    session?: number
  }> = new Map()
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private status: ConnectionStatus = 'disconnected'
  // URI of the currently open document and its session epoch. didOpen starts a
  // new session, didClose ends one; responses belonging to an older session or
  // a different URI are diagnostics of a dead context and must be discarded.
  private activeUri: string | null = null
  private sessionId = 0

  private onMessage?: (message: LSPMessage) => void
  private onStatusChange?: (status: ConnectionStatus) => void
  private onDiagnostics?: (uri: string, diagnostics: Diagnostic[]) => void
  private onDiagnosticEntry?: (entry: DiagnosticEntry) => void
  private onCompletion?: (items: CompletionItem[]) => void

  constructor(options: WebSocketClientOptions) {
    this.url = options.url
    this.reconnectAttempts = options.reconnectAttempts ?? 10
    this.reconnectInterval = options.reconnectInterval ?? 1000
    this.onMessage = options.onMessage
    this.onStatusChange = options.onStatusChange
    this.onDiagnostics = options.onDiagnostics
    this.onDiagnosticEntry = options.onDiagnosticEntry
    this.onCompletion = options.onCompletion
  }

  private setStatus(status: ConnectionStatus): void {
    this.status = status
    this.onStatusChange?.(status)
  }

  connect(): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      return
    }

    this.setStatus('connecting')

    try {
      this.ws = new WebSocket(this.url)

      this.ws.onopen = () => {
        console.log('[WebSocket] Connected')
        this.currentAttempt = 0
        this.setStatus('connected')
      }

      this.ws.onmessage = (event) => {
        this.handleMessage(event.data)
      }

      this.ws.onclose = (event) => {
        console.log('[WebSocket] Closed:', event.code, event.reason)
        this.setStatus('disconnected')
        this.attemptReconnect()
      }

      this.ws.onerror = (error) => {
        console.error('[WebSocket] Error:', error)
      }
    } catch (error) {
      console.error('[WebSocket] Connection error:', error)
      this.setStatus('disconnected')
      this.attemptReconnect()
    }
  }

  private attemptReconnect(): void {
    if (this.currentAttempt >= this.reconnectAttempts) {
      console.log('[WebSocket] Max reconnection attempts reached')
      return
    }

    // Exponential backoff
    const delay = this.reconnectInterval * Math.pow(2, this.currentAttempt)
    this.currentAttempt++

    console.log(`[WebSocket] Reconnecting in ${delay}ms (attempt ${this.currentAttempt}/${this.reconnectAttempts})`)

    this.reconnectTimer = setTimeout(() => {
      this.connect()
    }, delay)
  }

  disconnect(): void {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }

    if (this.ws) {
      this.ws.close()
      this.ws = null
    }

    this.setStatus('disconnected')
  }

  private handleMessage(data: string): void {
    try {
      const message: LSPMessage = JSON.parse(data)
      this.onMessage?.(message)

      // Handle diagnostics in result (before resolving pending request)
      if (message.result && typeof message.result === 'object' && 'diagnostics' in (message.result as object)) {
        const result = message.result as DiagnosticEntry
        const pending = message.id !== undefined
          ? this.pendingRequests.get(message.id as number)
          : undefined

        // Discard results from a dead session (document closed/reopened while
        // the check was in flight) or from a URI that is no longer active.
        if (this.isStaleDiagnostic(result.uri, pending?.session)) {
          console.warn(
            `[WebSocket] Discarding stale diagnostics for ${result.uri} ` +
            `(response session ${pending?.session ?? 'n/a'}, current session ${this.sessionId}, ` +
            `active URI ${this.activeUri ?? 'none'})`
          )
        } else {
          this.onDiagnostics?.(result.uri, result.diagnostics)
          // Full cached entry (version/timestamp/comparison) is present on
          // didOpen/didChange/setDialect results.
          if (typeof result.version === 'number' && typeof result.timestamp === 'string') {
            this.onDiagnosticEntry?.(result)
          }
        }
      }

      // Handle completion response in result
      if (message.result && typeof message.result === 'object' && 'items' in (message.result as object)) {
        const result = message.result as { items: CompletionItem[] }
        this.onCompletion?.(result.items)
      }

      // Handle response to pending request
      if (message.id !== undefined && this.pendingRequests.has(message.id as number)) {
        const pending = this.pendingRequests.get(message.id as number)!
        this.pendingRequests.delete(message.id as number)

        if (message.error) {
          pending.reject(message.error)
        } else {
          pending.resolve(message.result)
        }
        return
      }

      // Handle notifications
      if (message.method === 'textDocument/publishDiagnostics') {
        const params = message.params as { uri: string; diagnostics: Diagnostic[] }
        if (this.isStaleDiagnostic(params.uri, undefined)) {
          console.warn(
            `[WebSocket] Discarding stale publishDiagnostics for ${params.uri} ` +
            `(active URI ${this.activeUri ?? 'none'})`
          )
        } else {
          this.onDiagnostics?.(params.uri, params.diagnostics)
        }
      }
    } catch (error) {
      console.error('[WebSocket] Failed to parse message:', error)
    }
  }

  /**
   * Decide whether diagnostics for a URI must be discarded.
   *
   * A result is stale when:
   * - it was produced by a request from an older session (the document was
   *   closed/reopened while the asynchronous check was still running), or
   * - its URI does not match the currently active document.
   *
   * When no document is open yet (activeUri === null) and the response carries
   * no session tag, results are accepted for backward compatibility.
   */
  private isStaleDiagnostic(uri: string, responseSession?: number): boolean {
    if (responseSession !== undefined && responseSession !== this.sessionId) {
      return true
    }
    if (this.activeUri !== null && uri !== this.activeUri) {
      return true
    }
    return false
  }

  private send(message: LSPMessage): void {
    if (this.ws?.readyState !== WebSocket.OPEN) {
      console.warn('[WebSocket] Cannot send message, not connected')
      return
    }

    this.ws.send(JSON.stringify(message))
  }

  private sendRequest(
    method: string,
    params: Record<string, unknown>,
    context?: { uri?: string; session?: number }
  ): Promise<unknown> {
    return new Promise((resolve, reject) => {
      const id = ++this.messageId

      this.pendingRequests.set(id, {
        resolve,
        reject,
        uri: context?.uri,
        session: context?.session,
      })

      this.send({
        jsonrpc: '2.0',
        id,
        method,
        params,
      })

      // Timeout after 5 seconds
      setTimeout(() => {
        if (this.pendingRequests.has(id)) {
          this.pendingRequests.delete(id)
          reject(new Error('Request timeout'))
        }
      }, 5000)
    })
  }

  // LSP Methods

  async didOpen(uri: string, text: string, languageId = 'sql'): Promise<DiagnosticEntry> {
    // Opening a (re)starts the document session: any response still in flight
    // from a previous session must be discarded when it arrives.
    this.activeUri = uri
    const session = ++this.sessionId

    return await this.sendRequest(
      'textDocument/didOpen',
      {
        textDocument: {
          uri,
          languageId,
          version: 1,
          text,
        },
      },
      { uri, session }
    ) as DiagnosticEntry
  }

  async didChange(uri: string, text: string): Promise<DiagnosticEntry> {
    return await this.sendRequest(
      'textDocument/didChange',
      {
        textDocument: { uri },
        contentChanges: [{ text }],
      },
      { uri, session: this.sessionId }
    ) as DiagnosticEntry
  }

  async requestDiagnosticsHistory(uri: string): Promise<DiagnosticEntry[]> {
    const result = await this.sendRequest('diagnostics/history', {
      uri,
    }) as { uri: string; entries: DiagnosticEntry[] }

    return result.entries || []
  }

  async didClose(uri: string): Promise<void> {
    // End the session so any response still in flight for this document is
    // discarded if it arrives after the close.
    if (this.activeUri === uri) {
      this.activeUri = null
    }
    this.sessionId++

    this.send({
      jsonrpc: '2.0',
      method: 'textDocument/didClose',
      params: {
        textDocument: { uri },
      },
    })
  }

  async requestCompletion(uri: string, position: Position): Promise<CompletionItem[]> {
    const result = await this.sendRequest('textDocument/completion', {
      textDocument: { uri },
      position,
    }) as { items: CompletionItem[] }

    return result.items || []
  }

  async setDialect(uri: string, dialect: string): Promise<DiagnosticEntry> {
    return await this.sendRequest(
      'setDialect',
      {
        uri,
        dialect,
      },
      { uri, session: this.sessionId }
    ) as DiagnosticEntry
  }

  getStatus(): ConnectionStatus {
    return this.status
  }

  isConnected(): boolean {
    return this.status === 'connected'
  }
}

// Create singleton instance
let wsClient: WebSocketClient | null = null

export function getWebSocketClient(): WebSocketClient {
  if (!wsClient) {
    const wsUrl = import.meta.env.PROD
      ? `ws://${window.location.host}/ws`
      : 'ws://localhost:8000/ws'

    wsClient = new WebSocketClient({
      url: wsUrl,
    })
  }
  return wsClient
}

export function createWebSocketClient(options: WebSocketClientOptions): WebSocketClient {
  return new WebSocketClient(options)
}

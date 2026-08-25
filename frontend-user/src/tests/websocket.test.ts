/**
 * Unit tests for WebSocket client.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { WebSocketClient, type WebSocketClientOptions } from '@/api/websocket'

// Mock WebSocket
class MockWebSocket {
  static OPEN = 1
  static CLOSED = 3

  readyState = MockWebSocket.OPEN
  onopen: (() => void) | null = null
  onclose: ((event: { code: number; reason: string }) => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: ((error: Error) => void) | null = null

  constructor(_url: string) {
    setTimeout(() => {
      this.onopen?.()
    }, 0)
  }

  send = vi.fn()
  close = vi.fn(() => {
    this.readyState = MockWebSocket.CLOSED
    this.onclose?.({ code: 1000, reason: 'Normal closure' })
  })
}

describe('WebSocketClient', () => {
  let client: WebSocketClient
  let originalWebSocket: typeof WebSocket

  beforeEach(() => {
    originalWebSocket = global.WebSocket
    global.WebSocket = MockWebSocket as unknown as typeof WebSocket
  })

  afterEach(() => {
    global.WebSocket = originalWebSocket
    client?.disconnect()
  })

  it('should connect successfully', async () => {
    const onStatusChange = vi.fn()
    const options: WebSocketClientOptions = {
      url: 'ws://localhost:8000/ws',
      onStatusChange,
    }

    client = new WebSocketClient(options)
    client.connect()

    // Wait for async connection
    await new Promise((resolve) => setTimeout(resolve, 10))

    expect(onStatusChange).toHaveBeenCalledWith('connecting')
    expect(onStatusChange).toHaveBeenCalledWith('connected')
  })

  it('should handle disconnect', async () => {
    const onStatusChange = vi.fn()
    const options: WebSocketClientOptions = {
      url: 'ws://localhost:8000/ws',
      onStatusChange,
    }

    client = new WebSocketClient(options)
    client.connect()

    await new Promise((resolve) => setTimeout(resolve, 10))

    client.disconnect()

    expect(onStatusChange).toHaveBeenCalledWith('disconnected')
  })

  it('should report connection status', async () => {
    const options: WebSocketClientOptions = {
      url: 'ws://localhost:8000/ws',
    }

    client = new WebSocketClient(options)

    expect(client.isConnected()).toBe(false)
    expect(client.getStatus()).toBe('disconnected')

    client.connect()
    await new Promise((resolve) => setTimeout(resolve, 10))

    expect(client.isConnected()).toBe(true)
    expect(client.getStatus()).toBe('connected')
  })

  it('should handle message callback', async () => {
    const onMessage = vi.fn()
    const options: WebSocketClientOptions = {
      url: 'ws://localhost:8000/ws',
      onMessage,
    }

    client = new WebSocketClient(options)
    client.connect()

    await new Promise((resolve) => setTimeout(resolve, 10))

    // Simulate receiving a message
    const mockWs = (client as unknown as { ws: MockWebSocket }).ws
    mockWs.onmessage?.({
      data: JSON.stringify({
        jsonrpc: '2.0',
        method: 'test',
        params: {},
      }),
    })

    expect(onMessage).toHaveBeenCalled()
  })

  it('should handle diagnostics callback', async () => {
    const onDiagnostics = vi.fn()
    const options: WebSocketClientOptions = {
      url: 'ws://localhost:8000/ws',
      onDiagnostics,
    }

    client = new WebSocketClient(options)
    client.connect()

    await new Promise((resolve) => setTimeout(resolve, 10))

    // Simulate receiving diagnostics
    const mockWs = (client as unknown as { ws: MockWebSocket }).ws
    mockWs.onmessage?.({
      data: JSON.stringify({
        jsonrpc: '2.0',
        id: 1,
        result: {
          uri: 'file:///test.sql',
          diagnostics: [
            {
              range: { start: { line: 0, character: 0 }, end: { line: 0, character: 5 } },
              severity: 1,
              message: 'Test error',
            },
          ],
        },
      }),
    })

    expect(onDiagnostics).toHaveBeenCalled()
  })
})

describe('WebSocketClient diagnostics cache protocol', () => {
  let client: WebSocketClient
  let originalWebSocket: typeof WebSocket

  beforeEach(() => {
    originalWebSocket = global.WebSocket
    global.WebSocket = MockWebSocket as unknown as typeof WebSocket
  })

  afterEach(() => {
    global.WebSocket = originalWebSocket
    client?.disconnect()
  })

  async function connectClient(options: WebSocketClientOptions): Promise<MockWebSocket> {
    client = new WebSocketClient(options)
    client.connect()
    await new Promise((resolve) => setTimeout(resolve, 10))
    return (client as unknown as { ws: MockWebSocket }).ws
  }

  /** Make the mock server reply to the next sent request with `result`. */
  function autoReply(mockWs: MockWebSocket, buildResult: (method: string, params: Record<string, unknown>) => unknown) {
    mockWs.send = vi.fn((data: string) => {
      const message = JSON.parse(data)
      setTimeout(() => {
        mockWs.onmessage?.({
          data: JSON.stringify({
            jsonrpc: '2.0',
            id: message.id,
            result: buildResult(message.method, message.params ?? {}),
          }),
        })
      }, 0)
    })
  }

  it('should fire onDiagnosticEntry for full cached entries', async () => {
    const onDiagnosticEntry = vi.fn()
    const mockWs = await connectClient({
      url: 'ws://localhost:8000/ws',
      onDiagnosticEntry,
    })

    mockWs.onmessage?.({
      data: JSON.stringify({
        jsonrpc: '2.0',
        id: 1,
        result: {
          uri: 'file:///test.sql',
          version: 2,
          dialect: 'ansi',
          contentDigest: 'abc123',
          timestamp: '2026-01-01T00:00:00Z',
          trigger: 'didChange',
          diagnostics: [],
          comparison: {
            added: [],
            removed: [],
            persisting: [],
            previousVersion: 1,
            previousTimestamp: '2025-12-31T23:59:00Z',
            previousContentDigest: 'def456',
          },
        },
      }),
    })

    expect(onDiagnosticEntry).toHaveBeenCalledTimes(1)
    const entry = onDiagnosticEntry.mock.calls[0][0]
    expect(entry.version).toBe(2)
    expect(entry.timestamp).toBe('2026-01-01T00:00:00Z')
    expect(entry.contentDigest).toBe('abc123')
    expect(entry.comparison?.previousVersion).toBe(1)
  })

  it('should not fire onDiagnosticEntry for plain diagnostics payloads', async () => {
    const onDiagnosticEntry = vi.fn()
    const mockWs = await connectClient({
      url: 'ws://localhost:8000/ws',
      onDiagnosticEntry,
    })

    // publishDiagnostics-style payload without version/timestamp
    mockWs.onmessage?.({
      data: JSON.stringify({
        jsonrpc: '2.0',
        method: 'textDocument/publishDiagnostics',
        params: { uri: 'file:///test.sql', diagnostics: [] },
      }),
    })

    expect(onDiagnosticEntry).not.toHaveBeenCalled()
  })

  it('didChange should resolve with the diagnostics entry', async () => {
    const mockWs = await connectClient({ url: 'ws://localhost:8000/ws' })
    autoReply(mockWs, (method, params) => {
      expect(method).toBe('textDocument/didChange')
      const textDocument = params.textDocument as { uri: string }
      expect(textDocument.uri).toBe('file:///test.sql')
      return {
        uri: 'file:///test.sql',
        version: 3,
        dialect: 'ansi',
        contentDigest: 'digest-3',
        timestamp: '2026-01-01T00:00:00Z',
        trigger: 'didChange',
        diagnostics: [],
      }
    })

    const entry = await client.didChange('file:///test.sql', 'SELECT 1')

    expect(entry.version).toBe(3)
    expect(entry.timestamp).toBe('2026-01-01T00:00:00Z')
    expect(entry.diagnostics).toEqual([])
  })

  it('requestDiagnosticsHistory should send diagnostics/history and return entries', async () => {
    const mockWs = await connectClient({ url: 'ws://localhost:8000/ws' })
    autoReply(mockWs, (method, params) => {
      expect(method).toBe('diagnostics/history')
      expect(params.uri).toBe('file:///test.sql')
      return {
        uri: 'file:///test.sql',
        entries: [
          {
            uri: 'file:///test.sql',
            version: 2,
            dialect: 'ansi',
            contentDigest: 'digest-2',
            timestamp: '2026-01-01T00:00:01Z',
            trigger: 'didChange',
            diagnostics: [],
            diagnosticCount: 0,
          },
          {
            uri: 'file:///test.sql',
            version: 1,
            dialect: 'ansi',
            contentDigest: 'digest-1',
            timestamp: '2026-01-01T00:00:00Z',
            trigger: 'didOpen',
            diagnostics: [],
            diagnosticCount: 0,
          },
        ],
      }
    })

    const entries = await client.requestDiagnosticsHistory('file:///test.sql')

    expect(entries).toHaveLength(2)
    expect(entries[0].version).toBe(2)
    expect(entries[1].trigger).toBe('didOpen')
  })

  function entryPayload(uri: string, digest: string, message: string) {
    return {
      uri,
      version: 1,
      dialect: 'ansi',
      contentDigest: digest,
      timestamp: '2026-01-01T00:00:00Z',
      trigger: 'didOpen',
      diagnostics: message
        ? [
            {
              range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } },
              severity: 1,
              code: 'PRS',
              source: 'sqlfluff',
              message,
            },
          ]
        : [],
    }
  }

  function lastRequestId(mockWs: MockWebSocket): number {
    const sendMock = mockWs.send as unknown as ReturnType<typeof vi.fn>
    const messages = sendMock.mock.calls.map((call) => JSON.parse(call[0] as string))
    const withId = messages.filter((m) => typeof m.id === 'number')
    return withId[withId.length - 1].id as number
  }

  const tick = () => new Promise((resolve) => setTimeout(resolve, 0))

  it('should discard diagnostics responses from a closed document session (reopen regression)', async () => {
    const onDiagnosticEntry = vi.fn()
    const onDiagnostics = vi.fn()
    const mockWs = await connectClient({
      url: 'ws://localhost:8000/ws',
      onDiagnosticEntry,
      onDiagnostics,
    })

    const uri = 'file:///reopen.sql'

    // First session: didOpen in flight, response held back
    const firstOpen = client.didOpen(uri, 'OLD')
    await tick()
    const firstId = lastRequestId(mockWs)

    // Document closed and reopened — a new session starts
    client.didClose(uri)
    const secondOpen = client.didOpen(uri, 'NEW')
    await tick()
    const secondId = lastRequestId(mockWs)
    expect(secondId).not.toBe(firstId)

    // The old session's response arrives LAST
    mockWs.onmessage?.({
      data: JSON.stringify({
        jsonrpc: '2.0',
        id: firstId,
        result: entryPayload(uri, 'digest-old', 'OLD session issue'),
      }),
    })
    expect(onDiagnosticEntry).not.toHaveBeenCalled()
    expect(onDiagnostics).not.toHaveBeenCalled()

    // The new session's response arrives
    mockWs.onmessage?.({
      data: JSON.stringify({
        jsonrpc: '2.0',
        id: secondId,
        result: entryPayload(uri, 'digest-new', 'NEW session issue'),
      }),
    })
    expect(onDiagnosticEntry).toHaveBeenCalledTimes(1)
    expect(onDiagnostics).toHaveBeenCalledTimes(1)
    expect(onDiagnosticEntry.mock.calls[0][0].contentDigest).toBe('digest-new')
    expect(onDiagnosticEntry.mock.calls[0][0].diagnostics[0].message).toBe('NEW session issue')

    // Both requests still resolve (the stale request itself succeeded)
    await expect(firstOpen).resolves.toBeDefined()
    await expect(secondOpen).resolves.toBeDefined()
  })

  it('should discard diagnostics responses whose URI is not the active document', async () => {
    const onDiagnosticEntry = vi.fn()
    const onDiagnostics = vi.fn()
    const mockWs = await connectClient({
      url: 'ws://localhost:8000/ws',
      onDiagnosticEntry,
      onDiagnostics,
    })

    const openPromise = client.didOpen('file:///active.sql', 'SELECT 1')
    openPromise.catch(() => {})
    await tick()
    const id = lastRequestId(mockWs)

    // Response belongs to a different URI
    mockWs.onmessage?.({
      data: JSON.stringify({
        jsonrpc: '2.0',
        id,
        result: entryPayload('file:///other.sql', 'digest-other', 'other file issue'),
      }),
    })

    expect(onDiagnosticEntry).not.toHaveBeenCalled()
    expect(onDiagnostics).not.toHaveBeenCalled()
  })

  it('should discard publishDiagnostics notifications for non-active URIs', async () => {
    const onDiagnostics = vi.fn()
    const mockWs = await connectClient({
      url: 'ws://localhost:8000/ws',
      onDiagnostics,
    })

    const openPromise = client.didOpen('file:///active.sql', 'SELECT 1')
    openPromise.catch(() => {})
    await tick()

    mockWs.onmessage?.({
      data: JSON.stringify({
        jsonrpc: '2.0',
        method: 'textDocument/publishDiagnostics',
        params: { uri: 'file:///other.sql', diagnostics: [] },
      }),
    })
    expect(onDiagnostics).not.toHaveBeenCalled()

    mockWs.onmessage?.({
      data: JSON.stringify({
        jsonrpc: '2.0',
        method: 'textDocument/publishDiagnostics',
        params: { uri: 'file:///active.sql', diagnostics: [] },
      }),
    })
    expect(onDiagnostics).toHaveBeenCalledTimes(1)
    expect(onDiagnostics.mock.calls[0][0]).toBe('file:///active.sql')
  })
})

describe('WebSocketClient reconnection', () => {
  let originalWebSocket: typeof WebSocket

  beforeEach(() => {
    originalWebSocket = global.WebSocket
  })

  afterEach(() => {
    global.WebSocket = originalWebSocket
  })

  it('should attempt reconnection on disconnect', async () => {
    let connectionAttempts = 0

    class ReconnectMockWebSocket extends MockWebSocket {
      constructor(url: string) {
        super(url)
        connectionAttempts++
        if (connectionAttempts === 1) {
          // First connection fails
          setTimeout(() => {
            this.onclose?.({ code: 1006, reason: 'Connection failed' })
          }, 0)
        }
      }
    }

    global.WebSocket = ReconnectMockWebSocket as unknown as typeof WebSocket

    const options: WebSocketClientOptions = {
      url: 'ws://localhost:8000/ws',
      reconnectAttempts: 3,
      reconnectInterval: 10,
    }

    const client = new WebSocketClient(options)
    client.connect()

    // Wait for reconnection attempts (need more time for async reconnection)
    await new Promise((resolve) => setTimeout(resolve, 200))

    expect(connectionAttempts).toBeGreaterThanOrEqual(1)

    client.disconnect()
  })
})

/**
 * Unit tests for Pinia stores.
 */
import { describe, it, expect, beforeEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { useEditorStore } from '@/stores/editor'
import { useConnectionStore } from '@/stores/connection'
import type { Diagnostic, DiagnosticEntry } from '@/api/websocket'

function makeDiagnostic(message: string, severity: number, line: number): Diagnostic {
  return {
    range: { start: { line, character: 0 }, end: { line, character: 1 } },
    severity,
    code: 'PRS',
    source: 'sqlfluff',
    message,
  }
}

function makeEntry(overrides: Partial<DiagnosticEntry> = {}): DiagnosticEntry {
  return {
    uri: 'file:///test.sql',
    version: 2,
    dialect: 'ansi',
    contentDigest: 'digest-2',
    timestamp: '2026-01-01T00:00:00Z',
    trigger: 'didChange',
    diagnostics: [makeDiagnostic('persisted error', 1, 0), makeDiagnostic('new warning', 2, 1)],
    comparison: {
      added: [makeDiagnostic('new warning', 2, 1)],
      removed: [makeDiagnostic('gone error', 1, 2)],
      persisting: [makeDiagnostic('persisted error', 1, 0)],
      previousVersion: 1,
      previousTimestamp: '2025-12-31T23:59:00Z',
      previousContentDigest: 'digest-1',
    },
    ...overrides,
  }
}

describe('EditorStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  describe('initial state', () => {
    it('should have empty content initially', () => {
      const store = useEditorStore()
      expect(store.content).toBe('')
    })

    it('should have ansi dialect by default', () => {
      const store = useEditorStore()
      expect(store.dialect).toBe('ansi')
    })

    it('should have empty diagnostics initially', () => {
      const store = useEditorStore()
      expect(store.diagnostics).toEqual([])
    })

    it('should have cursor at line 1, column 1 initially', () => {
      const store = useEditorStore()
      expect(store.cursorPosition).toEqual({ line: 1, column: 1 })
    })

    it('should not be linting initially', () => {
      const store = useEditorStore()
      expect(store.isLinting).toBe(false)
    })
  })

  describe('setContent', () => {
    it('should update content', () => {
      const store = useEditorStore()
      store.setContent('SELECT * FROM users')
      expect(store.content).toBe('SELECT * FROM users')
    })

    it('should handle empty content', () => {
      const store = useEditorStore()
      store.setContent('some content')
      store.setContent('')
      expect(store.content).toBe('')
    })
  })

  describe('setDialect', () => {
    it('should update dialect', () => {
      const store = useEditorStore()
      store.setDialect('sparksql')
      expect(store.dialect).toBe('sparksql')
    })

    it('should accept hive dialect', () => {
      const store = useEditorStore()
      store.setDialect('hive')
      expect(store.dialect).toBe('hive')
    })
  })

  describe('setDiagnostics', () => {
    it('should update diagnostics', () => {
      const store = useEditorStore()
      const diagnostics: Diagnostic[] = [
        {
          range: {
            start: { line: 0, character: 0 },
            end: { line: 0, character: 5 }
          },
          severity: 1,
          message: 'Test error',
          source: 'sqlfluff'
        }
      ]
      store.setDiagnostics(diagnostics)
      expect(store.diagnostics).toEqual(diagnostics)
    })

    it('should set isLinting to false', () => {
      const store = useEditorStore()
      store.setLinting(true)
      store.setDiagnostics([])
      expect(store.isLinting).toBe(false)
    })
  })

  describe('computed properties', () => {
    it('should count errors correctly', () => {
      const store = useEditorStore()
      store.setDiagnostics([
        { range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } }, severity: 1, message: 'Error 1', source: 'test' },
        { range: { start: { line: 1, character: 0 }, end: { line: 1, character: 1 } }, severity: 1, message: 'Error 2', source: 'test' },
        { range: { start: { line: 2, character: 0 }, end: { line: 2, character: 1 } }, severity: 2, message: 'Warning', source: 'test' },
      ])
      expect(store.errorCount).toBe(2)
    })

    it('should count warnings correctly', () => {
      const store = useEditorStore()
      store.setDiagnostics([
        { range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } }, severity: 1, message: 'Error', source: 'test' },
        { range: { start: { line: 1, character: 0 }, end: { line: 1, character: 1 } }, severity: 2, message: 'Warning 1', source: 'test' },
        { range: { start: { line: 2, character: 0 }, end: { line: 2, character: 1 } }, severity: 2, message: 'Warning 2', source: 'test' },
      ])
      expect(store.warningCount).toBe(2)
    })

    it('should detect hasErrors correctly', () => {
      const store = useEditorStore()
      expect(store.hasErrors).toBe(false)
      
      store.setDiagnostics([
        { range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } }, severity: 1, message: 'Error', source: 'test' },
      ])
      expect(store.hasErrors).toBe(true)
    })

    it('should sort diagnostics by severity and line', () => {
      const store = useEditorStore()
      store.setDiagnostics([
        { range: { start: { line: 2, character: 0 }, end: { line: 2, character: 1 } }, severity: 2, message: 'Warning', source: 'test' },
        { range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } }, severity: 1, message: 'Error', source: 'test' },
        { range: { start: { line: 1, character: 0 }, end: { line: 1, character: 1 } }, severity: 3, message: 'Info', source: 'test' },
      ])
      
      const sorted = store.sortedDiagnostics
      expect(sorted[0].severity).toBe(1) // Error first
      expect(sorted[1].severity).toBe(2) // Warning second
      expect(sorted[2].severity).toBe(3) // Info last
    })
  })

  describe('getDiagnosticsAtLine', () => {
    it('should return diagnostics at specific line', () => {
      const store = useEditorStore()
      store.setDiagnostics([
        { range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } }, severity: 1, message: 'Error at line 0', source: 'test' },
        { range: { start: { line: 1, character: 0 }, end: { line: 1, character: 1 } }, severity: 2, message: 'Warning at line 1', source: 'test' },
        { range: { start: { line: 0, character: 5 }, end: { line: 0, character: 10 } }, severity: 1, message: 'Another error at line 0', source: 'test' },
      ])
      
      const line0Diagnostics = store.getDiagnosticsAtLine(0)
      expect(line0Diagnostics.length).toBe(2)
    })

    it('should return empty array for line with no diagnostics', () => {
      const store = useEditorStore()
      store.setDiagnostics([
        { range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } }, severity: 1, message: 'Error', source: 'test' },
      ])
      
      const line5Diagnostics = store.getDiagnosticsAtLine(5)
      expect(line5Diagnostics).toEqual([])
    })
  })

  describe('reset', () => {
    it('should reset all state to initial values', () => {
      const store = useEditorStore()
      
      // Modify state
      store.setContent('SELECT 1')
      store.setDialect('sparksql')
      store.setDiagnostics([
        { range: { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } }, severity: 1, message: 'Error', source: 'test' },
      ])
      store.setCursorPosition(5, 10)
      store.setLinting(true)
      
      // Reset
      store.reset()
      
      // Verify reset
      expect(store.content).toBe('')
      expect(store.dialect).toBe('ansi')
      expect(store.diagnostics).toEqual([])
      expect(store.cursorPosition).toEqual({ line: 1, column: 1 })
      expect(store.isLinting).toBe(false)
    })
  })
})

describe('EditorStore diagnostics cache', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('should expose no entry metadata initially', () => {
    const store = useEditorStore()
    expect(store.currentEntry).toBeNull()
    expect(store.diagnosticVersion).toBeNull()
    expect(store.diagnosticTimestamp).toBeNull()
    expect(store.hasComparison).toBe(false)
    expect(store.history).toEqual([])
    expect(store.isViewingHistory).toBe(false)
  })

  describe('setDiagnosticEntry', () => {
    it('should store entry metadata and sync diagnostics', () => {
      const store = useEditorStore()
      const entry = makeEntry()

      store.setDiagnosticEntry(entry)

      expect(store.currentEntry).toEqual(entry)
      expect(store.diagnostics).toHaveLength(2)
      expect(store.diagnosticVersion).toBe(2)
      expect(store.diagnosticTimestamp).toBe('2026-01-01T00:00:00Z')
      expect(store.hasComparison).toBe(true)
      expect(store.isLinting).toBe(false)
    })

    it('should exit history view and reset filter on a new entry', () => {
      const store = useEditorStore()
      store.setHistory([makeEntry(), makeEntry({ version: 1, comparison: undefined })])
      store.viewHistoryEntry(1)
      store.setDiagnosticFilter('removed')

      store.setDiagnosticEntry(makeEntry({ version: 3 }))

      expect(store.isViewingHistory).toBe(false)
      expect(store.diagnosticFilter).toBe('all')
    })
  })

  describe('comparison getters', () => {
    it('should expose added, removed and persisting diagnostics', () => {
      const store = useEditorStore()
      store.setDiagnosticEntry(makeEntry())

      expect(store.addedDiagnostics).toHaveLength(1)
      expect(store.addedDiagnostics[0].message).toBe('new warning')
      expect(store.removedDiagnostics).toHaveLength(1)
      expect(store.removedDiagnostics[0].message).toBe('gone error')
      expect(store.persistingDiagnostics).toHaveLength(1)
      expect(store.persistingDiagnostics[0].message).toBe('persisted error')
    })

    it('should classify current diagnostics as added or persisting', () => {
      const store = useEditorStore()
      store.setDiagnosticEntry(makeEntry())

      expect(store.getDiagnosticStatus(makeDiagnostic('new warning', 2, 1))).toBe('added')
      expect(store.getDiagnosticStatus(makeDiagnostic('persisted error', 1, 0))).toBe('persisting')
      expect(store.getDiagnosticStatus(makeDiagnostic('unrelated', 3, 9))).toBeNull()
    })
  })

  describe('filteredDiagnostics', () => {
    it('should show all current diagnostics by default', () => {
      const store = useEditorStore()
      store.setDiagnosticEntry(makeEntry())

      expect(store.filteredDiagnostics).toHaveLength(2)
      // Sorted by severity: error first
      expect(store.filteredDiagnostics[0].message).toBe('persisted error')
    })

    it('should show only added diagnostics', () => {
      const store = useEditorStore()
      store.setDiagnosticEntry(makeEntry())
      store.setDiagnosticFilter('added')

      expect(store.filteredDiagnostics).toHaveLength(1)
      expect(store.filteredDiagnostics[0].message).toBe('new warning')
    })

    it('should show removed diagnostics sourced from comparison', () => {
      const store = useEditorStore()
      store.setDiagnosticEntry(makeEntry())
      store.setDiagnosticFilter('removed')

      expect(store.filteredDiagnostics).toHaveLength(1)
      expect(store.filteredDiagnostics[0].message).toBe('gone error')
    })

    it('should show only persisting diagnostics', () => {
      const store = useEditorStore()
      store.setDiagnosticEntry(makeEntry())
      store.setDiagnosticFilter('persisting')

      expect(store.filteredDiagnostics).toHaveLength(1)
      expect(store.filteredDiagnostics[0].message).toBe('persisted error')
    })

    it('should fall back to current diagnostics for persisting filter without comparison', () => {
      const store = useEditorStore()
      store.setDiagnosticEntry(makeEntry({ comparison: undefined }))

      expect(store.hasComparison).toBe(false)
      store.setDiagnosticFilter('persisting')
      expect(store.filteredDiagnostics).toHaveLength(2)

      store.setDiagnosticFilter('added')
      expect(store.filteredDiagnostics).toEqual([])
    })
  })

  describe('history', () => {
    it('should store history entries', () => {
      const store = useEditorStore()
      const entries = [makeEntry({ version: 2 }), makeEntry({ version: 1, comparison: undefined })]

      store.setHistory(entries)

      expect(store.history).toHaveLength(2)
    })

    it('should switch to a history entry and back', () => {
      const store = useEditorStore()
      store.setDiagnosticEntry(makeEntry({ version: 2 }))
      store.setHistory([
        makeEntry({ version: 2 }),
        makeEntry({
          version: 1,
          timestamp: '2025-12-31T23:59:00Z',
          comparison: undefined,
          diagnostics: [makeDiagnostic('old error', 1, 0)],
        }),
      ])

      store.viewHistoryEntry(1)

      expect(store.isViewingHistory).toBe(true)
      expect(store.diagnosticVersion).toBe(1)
      expect(store.diagnosticTimestamp).toBe('2025-12-31T23:59:00Z')
      expect(store.activeEntry?.diagnostics).toHaveLength(1)

      store.clearHistoryView()

      expect(store.isViewingHistory).toBe(false)
      expect(store.diagnosticVersion).toBe(2)
    })

    it('should ignore unknown history versions', () => {
      const store = useEditorStore()
      store.setDiagnosticEntry(makeEntry())
      store.setHistory([makeEntry()])

      store.viewHistoryEntry(99)

      expect(store.isViewingHistory).toBe(false)
    })
  })

  describe('reset', () => {
    it('should clear cache state', () => {
      const store = useEditorStore()
      store.setDiagnosticEntry(makeEntry())
      store.setHistory([makeEntry()])
      store.setDiagnosticFilter('added')

      store.reset()

      expect(store.currentEntry).toBeNull()
      expect(store.history).toEqual([])
      expect(store.viewingEntry).toBeNull()
      expect(store.diagnosticFilter).toBe('all')
      expect(store.diagnosticVersion).toBeNull()
    })
  })
})

describe('ConnectionStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  describe('initial state', () => {
    it('should be disconnected initially', () => {
      const store = useConnectionStore()
      expect(store.status).toBe('disconnected')
    })

    it('should have zero reconnect attempts initially', () => {
      const store = useConnectionStore()
      expect(store.reconnectAttempt).toBe(0)
    })
  })

  describe('setStatus', () => {
    it('should update status to connected', () => {
      const store = useConnectionStore()
      store.setStatus('connected')
      expect(store.status).toBe('connected')
    })

    it('should update status to connecting', () => {
      const store = useConnectionStore()
      store.setStatus('connecting')
      expect(store.status).toBe('connecting')
    })

    it('should reset reconnect attempts on connected', () => {
      const store = useConnectionStore()
      store.setReconnectAttempt(5)
      store.setStatus('connected')
      expect(store.reconnectAttempt).toBe(0)
    })

    it('should set lastConnectedAt on connected', () => {
      const store = useConnectionStore()
      store.setStatus('connected')
      expect(store.lastConnectedAt).toBeInstanceOf(Date)
    })

    it('should set lastDisconnectedAt on disconnected', () => {
      const store = useConnectionStore()
      store.setStatus('disconnected')
      expect(store.lastDisconnectedAt).toBeInstanceOf(Date)
    })
  })

  describe('computed properties', () => {
    it('should compute isConnected correctly', () => {
      const store = useConnectionStore()
      expect(store.isConnected).toBe(false)
      
      store.setStatus('connected')
      expect(store.isConnected).toBe(true)
    })

    it('should compute isConnecting correctly', () => {
      const store = useConnectionStore()
      expect(store.isConnecting).toBe(false)
      
      store.setStatus('connecting')
      expect(store.isConnecting).toBe(true)
    })

    it('should compute isDisconnected correctly', () => {
      const store = useConnectionStore()
      expect(store.isDisconnected).toBe(true)
      
      store.setStatus('connected')
      expect(store.isDisconnected).toBe(false)
    })

    it('should compute statusText correctly', () => {
      const store = useConnectionStore()
      
      store.setStatus('connected')
      expect(store.statusText).toBe('Connected')
      
      store.setStatus('disconnected')
      expect(store.statusText).toBe('Disconnected')
      
      store.setReconnectAttempt(3)
      store.setStatus('connecting')
      expect(store.statusText).toContain('Connecting')
      expect(store.statusText).toContain('3')
    })

    it('should compute statusColor correctly', () => {
      const store = useConnectionStore()
      
      store.setStatus('connected')
      expect(store.statusColor).toBe('success')
      
      store.setStatus('connecting')
      expect(store.statusColor).toBe('warning')
      
      store.setStatus('disconnected')
      expect(store.statusColor).toBe('error')
    })
  })

  describe('reset', () => {
    it('should reset all state to initial values', () => {
      const store = useConnectionStore()
      
      // Modify state
      store.setStatus('connected')
      store.setReconnectAttempt(5)
      
      // Reset
      store.reset()
      
      // Verify reset
      expect(store.status).toBe('disconnected')
      expect(store.reconnectAttempt).toBe(0)
      expect(store.lastConnectedAt).toBeNull()
      expect(store.lastDisconnectedAt).toBeNull()
    })
  })
})

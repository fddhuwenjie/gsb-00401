/**
 * Editor state management using Pinia.
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { Diagnostic, DiagnosticEntry } from '@/api/websocket'

export type SqlDialect = 'ansi' | 'sparksql' | 'hive'

export type DiagnosticFilter = 'all' | 'added' | 'removed' | 'persisting'

export interface EditorState {
  content: string
  dialect: SqlDialect
  diagnostics: Diagnostic[]
  cursorPosition: { line: number; column: number }
  isLinting: boolean
}

/**
 * Build a stable identity key for a diagnostic, mirroring the backend
 * fingerprint (severity + code + message + start position), so the UI can
 * tag a live diagnostic as "added" or "persisting".
 */
export function diagnosticFingerprint(diagnostic: Diagnostic): string {
  return [
    diagnostic.severity,
    diagnostic.code ?? '',
    diagnostic.message,
    diagnostic.range.start.line,
    diagnostic.range.start.character,
  ].join('|')
}

export const useEditorStore = defineStore('editor', () => {
  // State
  const content = ref('')
  const dialect = ref<SqlDialect>('ansi')
  const diagnostics = ref<Diagnostic[]>([])
  const cursorPosition = ref({ line: 1, column: 1 })
  const isLinting = ref(false)
  const documentUri = ref('file:///editor.sql')

  // Diagnostics cache / history state
  const currentEntry = ref<DiagnosticEntry | null>(null)
  const history = ref<DiagnosticEntry[]>([])
  const viewingEntry = ref<DiagnosticEntry | null>(null)
  const diagnosticFilter = ref<DiagnosticFilter>('all')

  // Getters
  const errorCount = computed(() =>
    diagnostics.value.filter(d => d.severity === 1).length
  )

  const warningCount = computed(() =>
    diagnostics.value.filter(d => d.severity === 2).length
  )

  const infoCount = computed(() =>
    diagnostics.value.filter(d => d.severity === 3 || d.severity === 4).length
  )

  const hasErrors = computed(() => errorCount.value > 0)

  const sortedDiagnostics = computed(() => {
    return [...diagnostics.value].sort((a, b) => {
      // Sort by severity first (errors first)
      if (a.severity !== b.severity) {
        return a.severity - b.severity
      }
      // Then by line number
      return a.range.start.line - b.range.start.line
    })
  })

  // The entry currently shown in the panel: a history entry while inspecting
  // history, otherwise the latest live entry.
  const activeEntry = computed<DiagnosticEntry | null>(() =>
    viewingEntry.value ?? currentEntry.value
  )

  const isViewingHistory = computed(() => viewingEntry.value !== null)

  const hasComparison = computed(() => !!activeEntry.value?.comparison)

  const addedDiagnostics = computed<Diagnostic[]>(
    () => activeEntry.value?.comparison?.added ?? []
  )

  const removedDiagnostics = computed<Diagnostic[]>(
    () => activeEntry.value?.comparison?.removed ?? []
  )

  const persistingDiagnostics = computed<Diagnostic[]>(
    () => activeEntry.value?.comparison?.persisting ?? []
  )

  const diagnosticVersion = computed<number | null>(
    () => activeEntry.value?.version ?? null
  )

  const diagnosticTimestamp = computed<string | null>(
    () => activeEntry.value?.timestamp ?? null
  )

  /**
   * Diagnostics shown after applying the comparison filter. The "removed"
   * category is not part of the current diagnostics, so it is sourced from
   * the comparison payload directly.
   */
  const filteredDiagnostics = computed<Diagnostic[]>(() => {
    const entry = activeEntry.value
    const comparison = entry?.comparison

    let list: Diagnostic[]
    switch (diagnosticFilter.value) {
      case 'added':
        list = comparison ? [...comparison.added] : []
        break
      case 'removed':
        list = comparison ? [...comparison.removed] : []
        break
      case 'persisting':
        list = comparison ? [...comparison.persisting] : [...(entry?.diagnostics ?? [])]
        break
      default:
        list = [...(entry?.diagnostics ?? [])]
    }

    return list.sort((a, b) => {
      if (a.severity !== b.severity) {
        return a.severity - b.severity
      }
      return a.range.start.line - b.range.start.line
    })
  })

  /**
   * Classify a (current) diagnostic against the comparison: added issues are
   * new in this version, persisting issues also existed in the previous one.
   */
  function getDiagnosticStatus(diagnostic: Diagnostic): 'added' | 'persisting' | null {
    const comparison = activeEntry.value?.comparison
    if (!comparison) return null

    const fp = diagnosticFingerprint(diagnostic)
    if (comparison.added.some(d => diagnosticFingerprint(d) === fp)) {
      return 'added'
    }
    if (comparison.persisting.some(d => diagnosticFingerprint(d) === fp)) {
      return 'persisting'
    }
    return null
  }

  // Actions
  function setContent(newContent: string) {
    content.value = newContent
  }

  function setDialect(newDialect: SqlDialect) {
    dialect.value = newDialect
  }

  function setDiagnostics(newDiagnostics: Diagnostic[]) {
    diagnostics.value = newDiagnostics
    isLinting.value = false
  }

  /**
   * Record a full diagnostics entry (version, timestamp, digest, comparison)
   * produced by didOpen/didChange/setDialect.
   */
  function setDiagnosticEntry(entry: DiagnosticEntry) {
    currentEntry.value = entry
    diagnostics.value = entry.diagnostics ?? []
    viewingEntry.value = null
    diagnosticFilter.value = 'all'
    isLinting.value = false
  }

  function setHistory(entries: DiagnosticEntry[]) {
    history.value = entries
  }

  function viewHistoryEntry(version: number) {
    const entry = history.value.find(e => e.version === version)
    if (entry) {
      viewingEntry.value = entry
      diagnosticFilter.value = 'all'
    }
  }

  function clearHistoryView() {
    viewingEntry.value = null
    diagnosticFilter.value = 'all'
  }

  function setDiagnosticFilter(filter: DiagnosticFilter) {
    diagnosticFilter.value = filter
  }

  function clearDiagnostics() {
    diagnostics.value = []
    currentEntry.value = null
    viewingEntry.value = null
    diagnosticFilter.value = 'all'
  }

  function setCursorPosition(line: number, column: number) {
    cursorPosition.value = { line, column }
  }

  function setLinting(linting: boolean) {
    isLinting.value = linting
  }

  function getDiagnosticsAtLine(line: number): Diagnostic[] {
    return diagnostics.value.filter(d => d.range.start.line === line)
  }

  function reset() {
    content.value = ''
    dialect.value = 'ansi'
    diagnostics.value = []
    cursorPosition.value = { line: 1, column: 1 }
    isLinting.value = false
    currentEntry.value = null
    history.value = []
    viewingEntry.value = null
    diagnosticFilter.value = 'all'
  }

  return {
    // State
    content,
    dialect,
    diagnostics,
    cursorPosition,
    isLinting,
    documentUri,
    currentEntry,
    history,
    viewingEntry,
    diagnosticFilter,

    // Getters
    errorCount,
    warningCount,
    infoCount,
    hasErrors,
    sortedDiagnostics,
    activeEntry,
    isViewingHistory,
    hasComparison,
    addedDiagnostics,
    removedDiagnostics,
    persistingDiagnostics,
    diagnosticVersion,
    diagnosticTimestamp,
    filteredDiagnostics,

    // Actions
    setContent,
    setDialect,
    setDiagnostics,
    setDiagnosticEntry,
    setHistory,
    viewHistoryEntry,
    clearHistoryView,
    setDiagnosticFilter,
    clearDiagnostics,
    setCursorPosition,
    setLinting,
    getDiagnosticsAtLine,
    getDiagnosticStatus,
    reset,
  }
})

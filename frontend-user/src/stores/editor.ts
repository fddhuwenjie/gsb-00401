/**
 * Editor state management using Pinia.
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type {
  Diagnostic,
  DiagnosticHistoryEntry,
  DiagnosticsResult,
} from '@/api/websocket'

export type SqlDialect = 'ansi' | 'sparksql' | 'hive'

export type DiagnosticFilter = 'all' | 'added' | 'removed' | 'persisting'

export interface EditorState {
  content: string
  dialect: SqlDialect
  diagnostics: Diagnostic[]
  cursorPosition: { line: number; column: number }
  isLinting: boolean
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
  const diagnosticVersion = ref(0)
  const diagnosticTimestamp = ref('')
  const diagnosticContentHash = ref('')
  const addedDiagnostics = ref<Diagnostic[]>([])
  const removedDiagnostics = ref<Diagnostic[]>([])
  const persistingDiagnostics = ref<Diagnostic[]>([])
  const diagnosticHistory = ref<DiagnosticHistoryEntry[]>([])
  const activeFilter = ref<DiagnosticFilter>('all')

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

  const addedCount = computed(() => addedDiagnostics.value.length)
  const removedCount = computed(() => removedDiagnostics.value.length)
  const persistingCount = computed(() => persistingDiagnostics.value.length)

  const sortedDiagnostics = computed(() => {
    return [...visibleDiagnostics.value].sort((a, b) => {
      // Sort by severity first (errors first)
      if (a.severity !== b.severity) {
        return a.severity - b.severity
      }
      // Then by line number
      return a.range.start.line - b.range.start.line
    })
  })

  const visibleDiagnostics = computed<Diagnostic[]>(() => {
    switch (activeFilter.value) {
      case 'added':
        return addedDiagnostics.value
      case 'removed':
        return removedDiagnostics.value
      case 'persisting':
        return persistingDiagnostics.value
      case 'all':
      default:
        return diagnostics.value
    }
  })

  const formattedTimestamp = computed(() => {
    if (!diagnosticTimestamp.value) return ''
    const date = new Date(diagnosticTimestamp.value)
    if (Number.isNaN(date.getTime())) return diagnosticTimestamp.value
    return date.toLocaleTimeString('zh-CN', {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    })
  })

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

  function setDiagnosticsResult(result: DiagnosticsResult) {
    diagnostics.value = result.diagnostics
    diagnosticVersion.value = result.version
    diagnosticTimestamp.value = result.timestamp
    diagnosticContentHash.value = result.contentHash
    addedDiagnostics.value = result.comparison.added
    removedDiagnostics.value = result.comparison.removed
    persistingDiagnostics.value = result.comparison.persisting
    diagnosticHistory.value = result.history
    isLinting.value = false
  }

  function setFilter(filter: DiagnosticFilter) {
    activeFilter.value = filter
  }

  function clearDiagnostics() {
    diagnostics.value = []
    addedDiagnostics.value = []
    removedDiagnostics.value = []
    persistingDiagnostics.value = []
    diagnosticHistory.value = []
    diagnosticVersion.value = 0
    diagnosticTimestamp.value = ''
    diagnosticContentHash.value = ''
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

  function getDiagnosticCategory(diagnostic: Diagnostic): DiagnosticFilter {
    const fingerprint = (d: Diagnostic) =>
      `${d.code ?? ''}|${d.message}|${d.range.start.line}|${d.range.start.character}`
    const target = fingerprint(diagnostic)
    if (addedDiagnostics.value.some(d => fingerprint(d) === target)) return 'added'
    if (removedDiagnostics.value.some(d => fingerprint(d) === target)) return 'removed'
    if (persistingDiagnostics.value.some(d => fingerprint(d) === target)) return 'persisting'
    return 'all'
  }

  function reset() {
    content.value = ''
    dialect.value = 'ansi'
    diagnostics.value = []
    cursorPosition.value = { line: 1, column: 1 }
    isLinting.value = false
    diagnosticVersion.value = 0
    diagnosticTimestamp.value = ''
    diagnosticContentHash.value = ''
    addedDiagnostics.value = []
    removedDiagnostics.value = []
    persistingDiagnostics.value = []
    diagnosticHistory.value = []
    activeFilter.value = 'all'
  }

  return {
    // State
    content,
    dialect,
    diagnostics,
    cursorPosition,
    isLinting,
    documentUri,
    diagnosticVersion,
    diagnosticTimestamp,
    diagnosticContentHash,
    addedDiagnostics,
    removedDiagnostics,
    persistingDiagnostics,
    diagnosticHistory,
    activeFilter,

    // Getters
    errorCount,
    warningCount,
    infoCount,
    hasErrors,
    addedCount,
    removedCount,
    persistingCount,
    sortedDiagnostics,
    visibleDiagnostics,
    formattedTimestamp,

    // Actions
    setContent,
    setDialect,
    setDiagnostics,
    setDiagnosticsResult,
    setFilter,
    clearDiagnostics,
    setCursorPosition,
    setLinting,
    getDiagnosticsAtLine,
    getDiagnosticCategory,
    reset,
  }
})

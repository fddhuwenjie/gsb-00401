/**
 * Editor state management using Pinia.
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type {
  Diagnostic,
  DiagnosticsComparison,
  DiagnosticsHistoryEntry,
  DiagnosticsMeta,
} from '@/api/websocket'

export type SqlDialect = 'ansi' | 'sparksql' | 'hive'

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
  const diagnosticsMeta = ref<DiagnosticsMeta | null>(null)
  const comparison = ref<DiagnosticsComparison | null>(null)
  const diagnosticsHistory = ref<DiagnosticsHistoryEntry[]>([])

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

  function setDiagnosticsWithMeta(newDiagnostics: Diagnostic[], meta?: DiagnosticsMeta) {
    setDiagnostics(newDiagnostics)
    if (meta) {
      diagnosticsMeta.value = {
        dialect: meta.dialect,
        digest: meta.digest,
        timestamp: meta.timestamp,
        sequence: meta.sequence,
      }
      comparison.value = meta.comparison ?? null
    }
  }

  /**
   * Apply a diagnostics response, ignoring results for other documents or
   * for versions older than the one currently displayed.
   *
   * Returns true when the result was applied.
   */
  function applyDiagnosticsResult(
    uri: string,
    newDiagnostics: Diagnostic[],
    meta?: DiagnosticsMeta
  ): boolean {
    if (uri !== documentUri.value) {
      return false
    }
    const currentSequence = diagnosticsMeta.value?.sequence
    if (
      meta?.sequence !== undefined &&
      currentSequence !== undefined &&
      meta.sequence < currentSequence
    ) {
      return false
    }
    setDiagnosticsWithMeta(newDiagnostics, meta)
    return true
  }

  /**
   * Apply a history response only when it belongs to the current document,
   * preventing async history replies from mismatching current diagnostics.
   *
   * Returns true when the history was applied.
   */
  function applyDiagnosticsHistory(uri: string, history: DiagnosticsHistoryEntry[]): boolean {
    if (uri !== documentUri.value) {
      return false
    }
    diagnosticsHistory.value = history
    return true
  }

  function setDiagnosticsHistory(history: DiagnosticsHistoryEntry[]) {
    diagnosticsHistory.value = history
  }

  function clearDiagnostics() {
    diagnostics.value = []
    diagnosticsMeta.value = null
    comparison.value = null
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
    diagnosticsMeta.value = null
    comparison.value = null
    diagnosticsHistory.value = []
  }

  return {
    // State
    content,
    dialect,
    diagnostics,
    cursorPosition,
    isLinting,
    documentUri,
    diagnosticsMeta,
    comparison,
    diagnosticsHistory,

    // Getters
    errorCount,
    warningCount,
    infoCount,
    hasErrors,
    sortedDiagnostics,

    // Actions
    setContent,
    setDialect,
    setDiagnostics,
    setDiagnosticsWithMeta,
    applyDiagnosticsResult,
    applyDiagnosticsHistory,
    setDiagnosticsHistory,
    clearDiagnostics,
    setCursorPosition,
    setLinting,
    getDiagnosticsAtLine,
    reset,
  }
})

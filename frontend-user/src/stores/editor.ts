/**
 * Editor state management using Pinia.
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type {
  Diagnostic,
  DiagnosticsComparison,
  DiagnosticsResult,
  DiagnosticsSnapshotSummary,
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

  // Diagnostics history / comparison state
  const comparison = ref<DiagnosticsComparison | null>(null)
  const currentSequence = ref<number | null>(null)
  const diagnosticsCreatedAt = ref<number | null>(null)
  const history = ref<DiagnosticsSnapshotSummary[]>([])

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

  /**
   * Apply a diagnostics result, guarding against out-of-order / stale updates.
   *
   * A result is ignored when:
   * - it targets a different document URI than the active one, or
   * - its sequence is not newer than the sequence already applied.
   *
   * Returns true when the result was applied.
   */
  function applyDiagnosticsResult(result: DiagnosticsResult): boolean {
    if (result.uri && result.uri !== documentUri.value) {
      return false
    }

    const incomingSeq = result.sequence ?? null
    if (
      incomingSeq !== null &&
      currentSequence.value !== null &&
      incomingSeq <= currentSequence.value
    ) {
      return false
    }

    diagnostics.value = result.diagnostics
    comparison.value = result.comparison ?? null
    currentSequence.value = incomingSeq
    diagnosticsCreatedAt.value = result.created_at ?? null
    isLinting.value = false
    return true
  }

  function setHistory(uri: string, snapshots: DiagnosticsSnapshotSummary[]) {
    // Ignore history that belongs to a stale document.
    if (uri && uri !== documentUri.value) {
      return
    }
    history.value = snapshots
  }

  function clearDiagnostics() {
    diagnostics.value = []
    comparison.value = null
    currentSequence.value = null
    diagnosticsCreatedAt.value = null
    history.value = []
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
    comparison.value = null
    currentSequence.value = null
    diagnosticsCreatedAt.value = null
    history.value = []
  }

  return {
    // State
    content,
    dialect,
    diagnostics,
    cursorPosition,
    isLinting,
    documentUri,
    comparison,
    currentSequence,
    diagnosticsCreatedAt,
    history,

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
    applyDiagnosticsResult,
    setHistory,
    clearDiagnostics,
    setCursorPosition,
    setLinting,
    getDiagnosticsAtLine,
    reset,
  }
})

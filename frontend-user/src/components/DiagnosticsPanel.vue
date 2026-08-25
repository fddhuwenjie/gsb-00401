<template>
  <div class="diagnostics-panel">
    <div class="panel-header">
      <span class="panel-title">问题</span>
      <span class="panel-count">{{ editorStore.diagnostics.length }}</span>
      <span v-if="producedAtText" class="panel-meta" :title="digestTitle">
        {{ producedAtText }}{{ versionText }}
      </span>
      <a-button type="text" size="small" @click="$emit('close')">
        <CloseOutlined />
      </a-button>
    </div>

    <!-- Comparison with previous version -->
    <div v-if="editorStore.comparison" class="comparison-bar">
      <span class="comparison-item comparison-added">
        <PlusCircleOutlined /> 新增 {{ editorStore.comparison.added.length }}
      </span>
      <span class="comparison-item comparison-resolved">
        <CheckCircleOutlined /> 已消失 {{ editorStore.comparison.resolved.length }}
      </span>
      <span class="comparison-item comparison-unchanged">
        <MinusCircleOutlined /> 仍存在 {{ editorStore.comparison.unchanged.length }}
      </span>
    </div>

    <div class="panel-content">
      <a-empty v-if="editorStore.diagnostics.length === 0" description="未检测到问题" />

      <div v-else class="diagnostics-list">
        <div
          v-for="(diagnostic, index) in editorStore.sortedDiagnostics"
          :key="index"
          class="diagnostic-item"
          @click="$emit('goto', diagnostic.range.start.line + 1, diagnostic.range.start.character + 1)"
        >
          <span :class="['severity-icon', getSeverityClass(diagnostic.severity)]">
            <ExclamationCircleOutlined v-if="diagnostic.severity === 1" />
            <WarningOutlined v-else-if="diagnostic.severity === 2" />
            <InfoCircleOutlined v-else />
          </span>
          <span class="diagnostic-message">{{ diagnostic.message }}</span>
          <span v-if="statusOf(diagnostic)" :class="['diagnostic-status', `status-${statusOf(diagnostic)}`]">
            {{ statusOf(diagnostic) === 'added' ? '新增' : '仍存在' }}
          </span>
          <span class="diagnostic-location">
            [Ln {{ diagnostic.range.start.line + 1 }}, Col {{ diagnostic.range.start.character + 1 }}]
          </span>
          <span v-if="diagnostic.code" class="diagnostic-code">{{ diagnostic.code }}</span>
        </div>
      </div>

      <!-- Resolved problems (disappeared since previous version) -->
      <template v-if="editorStore.comparison && editorStore.comparison.resolved.length > 0">
        <div class="section-divider">已消失的问题</div>
        <div class="diagnostics-list">
          <div
            v-for="(diagnostic, index) in editorStore.comparison.resolved"
            :key="`resolved-${index}`"
            class="diagnostic-item diagnostic-resolved"
          >
            <span class="severity-icon status-resolved">
              <CheckCircleOutlined />
            </span>
            <span class="diagnostic-message">{{ diagnostic.message }}</span>
            <span class="diagnostic-location">
              [Ln {{ diagnostic.range.start.line + 1 }}, Col {{ diagnostic.range.start.character + 1 }}]
            </span>
            <span v-if="diagnostic.code" class="diagnostic-code">{{ diagnostic.code }}</span>
          </div>
        </div>
      </template>

      <!-- Cached version history (in-process, last 10) -->
      <template v-if="editorStore.diagnosticsHistory.length > 0">
        <div class="section-divider" @click="showHistory = !showHistory">
          历史版本（{{ editorStore.diagnosticsHistory.length }}/10）
          <DownOutlined v-if="showHistory" />
          <RightOutlined v-else />
        </div>
        <div v-if="showHistory" class="history-list">
          <div
            v-for="entry in reversedHistory"
            :key="entry.sequence"
            class="history-item"
          >
            <span class="history-seq">#{{ entry.sequence }}</span>
            <span class="history-time">{{ formatTimestamp(entry.timestamp) }}</span>
            <span class="history-digest">{{ entry.digest.slice(0, 8) }}</span>
            <span class="history-dialect">{{ entry.dialect }}</span>
            <span class="history-count">{{ entry.diagnostics.length }} 个问题</span>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  CloseOutlined,
  ExclamationCircleOutlined,
  WarningOutlined,
  InfoCircleOutlined,
  PlusCircleOutlined,
  CheckCircleOutlined,
  MinusCircleOutlined,
  DownOutlined,
  RightOutlined,
} from '@ant-design/icons-vue'
import { useEditorStore } from '@/stores/editor'
import type { Diagnostic } from '@/api/websocket'

defineEmits<{
  (e: 'close'): void
  (e: 'goto', line: number, column: number): void
}>()

const editorStore = useEditorStore()
const showHistory = ref(false)

const producedAtText = computed(() => {
  const ts = editorStore.diagnosticsMeta?.timestamp
  return ts ? formatTimestamp(ts) : ''
})

const versionText = computed(() => {
  const seq = editorStore.diagnosticsMeta?.sequence
  return seq ? ` · 版本 #${seq}` : ''
})

const digestTitle = computed(() => {
  const digest = editorStore.diagnosticsMeta?.digest
  return digest ? `内容摘要: ${digest}` : ''
})

const reversedHistory = computed(() => [...editorStore.diagnosticsHistory].reverse())

function formatTimestamp(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString('zh-CN', { hour12: false })
}

function diagnosticKey(d: Diagnostic): string {
  return `${d.code}|${d.message}|${d.range.start.line}:${d.range.start.character}`
}

function statusOf(diagnostic: Diagnostic): 'added' | 'unchanged' | '' {
  const comparison = editorStore.comparison
  if (!comparison) return ''
  const key = diagnosticKey(diagnostic)
  if (comparison.added.some((d) => diagnosticKey(d) === key)) return 'added'
  if (comparison.unchanged.some((d) => diagnosticKey(d) === key)) return 'unchanged'
  return ''
}

function getSeverityClass(severity: number): string {
  switch (severity) {
    case 1:
      return 'severity-error'
    case 2:
      return 'severity-warning'
    case 3:
      return 'severity-info'
    case 4:
      return 'severity-hint'
    default:
      return 'severity-info'
  }
}
</script>

<style lang="scss" scoped>
@import '@/styles/variables.scss';

.diagnostics-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
  background-color: $bg-card;
  border-top: 1px solid $border-color;
}

.panel-header {
  display: flex;
  align-items: center;
  gap: $spacing-sm;
  padding: $spacing-sm $spacing-md;
  background-color: $bg-base;
  border-bottom: 1px solid $border-color;
}

.panel-title {
  font-weight: 600;
  color: $text-primary;
}

.panel-count {
  padding: 0 $spacing-sm;
  font-size: $font-size-sm;
  background-color: $primary-color;
  color: $text-inverse;
  border-radius: 10px;
}

.panel-meta {
  flex: 1;
  color: $text-secondary;
  font-size: $font-size-sm;
}

.comparison-bar {
  display: flex;
  align-items: center;
  gap: $spacing-md;
  padding: $spacing-xs $spacing-md;
  background-color: $bg-base;
  border-bottom: 1px solid $border-color;
}

.comparison-item {
  display: flex;
  align-items: center;
  gap: $spacing-xs;
  font-size: $font-size-sm;
}

.comparison-added {
  color: $error-color;
}

.comparison-resolved {
  color: $success-color;
}

.comparison-unchanged {
  color: $text-secondary;
}

.section-divider {
  display: flex;
  align-items: center;
  gap: $spacing-xs;
  margin-top: $spacing-sm;
  padding: $spacing-xs $spacing-md;
  color: $text-secondary;
  font-size: $font-size-sm;
  cursor: pointer;
  user-select: none;
}

.diagnostic-status {
  flex-shrink: 0;
  padding: 0 $spacing-xs;
  font-size: 11px;
  border-radius: $border-radius-sm;
}

.status-added {
  color: $error-color;
  background-color: rgba($error-color, 0.12);
}

.status-unchanged {
  color: $text-secondary;
  background-color: $bg-base;
}

.status-resolved {
  color: $success-color;
}

.diagnostic-resolved {
  opacity: 0.7;

  .diagnostic-message {
    text-decoration: line-through;
  }
}

.history-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 0 $spacing-sm;
}

.history-item {
  display: flex;
  align-items: center;
  gap: $spacing-md;
  padding: $spacing-xs $spacing-md;
  border-radius: $border-radius-sm;
  color: $text-secondary;
  font-size: $font-size-sm;
  font-family: $font-family-code;

  &:hover {
    background-color: $bg-base;
  }
}

.history-seq {
  flex-shrink: 0;
  color: $primary-color;
}

.history-count {
  margin-left: auto;
}

.panel-content {
  flex: 1;
  overflow-y: auto;
  padding: $spacing-sm;
}

.diagnostics-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.diagnostic-item {
  display: flex;
  align-items: center;
  gap: $spacing-sm;
  padding: $spacing-sm $spacing-md;
  border-radius: $border-radius-sm;
  cursor: pointer;
  transition: background-color $transition-fast;

  &:hover {
    background-color: $bg-base;
  }
}

.severity-icon {
  flex-shrink: 0;
  font-size: 14px;
}

.severity-error {
  color: $error-color;
}

.severity-warning {
  color: $warning-color;
}

.severity-info {
  color: $info-color;
}

.severity-hint {
  color: $text-secondary;
}

.diagnostic-message {
  flex: 1;
  color: $text-primary;
  font-size: $font-size-sm;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.diagnostic-location {
  flex-shrink: 0;
  color: $text-secondary;
  font-size: $font-size-sm;
  font-family: $font-family-code;
}

.diagnostic-code {
  flex-shrink: 0;
  padding: 0 $spacing-xs;
  font-size: 11px;
  background-color: $bg-base;
  border-radius: $border-radius-sm;
  color: $text-secondary;
}
</style>

<template>
  <div class="diagnostics-panel">
    <div class="panel-header">
      <span class="panel-title">问题</span>
      <span class="panel-count">{{ currentCount }}</span>
      <span v-if="editorStore.diagnosticTimestamp" class="panel-time" :title="'诊断产生时间（UTC' + editorStore.diagnosticTimestamp + '）'">
        <ClockCircleOutlined />
        {{ formatTime(editorStore.diagnosticTimestamp) }}
      </span>
      <span v-if="editorStore.diagnosticVersion !== null" class="panel-version">
        v{{ editorStore.diagnosticVersion }}
      </span>
      <span class="panel-spacer"></span>
      <a-button
        type="text"
        size="small"
        :class="{ 'history-active': showHistory }"
        title="诊断历史"
        @click="toggleHistory"
      >
        <HistoryOutlined />
      </a-button>
      <a-button type="text" size="small" @click="$emit('close')">
        <CloseOutlined />
      </a-button>
    </div>

    <div v-if="editorStore.isViewingHistory" class="history-banner">
      <RollbackOutlined />
      正在查看 v{{ editorStore.viewingEntry?.version }} 的历史结果
      <a-button type="link" size="small" @click="editorStore.clearHistoryView()">返回当前</a-button>
    </div>

    <div v-if="editorStore.hasComparison && !showHistory" class="filter-bar">
      <button
        v-for="filter in filters"
        :key="filter.key"
        type="button"
        :class="['filter-chip', `filter-${filter.key}`, { active: editorStore.diagnosticFilter === filter.key }]"
        @click="editorStore.setDiagnosticFilter(filter.key)"
      >
        {{ filter.label }}
        <span class="filter-count">{{ filter.count }}</span>
      </button>
    </div>

    <div class="panel-content">
      <div v-if="showHistory" class="history-list">
        <a-empty v-if="editorStore.history.length === 0" description="暂无历史记录" />
        <div
          v-for="entry in editorStore.history"
          :key="entry.version"
          :class="['history-item', { current: entry.version === editorStore.currentEntry?.version }]"
          @click="selectHistory(entry.version)"
        >
          <span class="history-version">v{{ entry.version }}</span>
          <span class="history-time">{{ formatTime(entry.timestamp) }}</span>
          <span class="history-trigger">{{ triggerLabel(entry.trigger) }}</span>
          <span class="history-dialect">{{ entry.dialect }}</span>
          <span class="history-count">{{ entry.diagnosticCount ?? entry.diagnostics.length }} 个问题</span>
        </div>
      </div>

      <template v-else>
        <a-empty v-if="editorStore.filteredDiagnostics.length === 0" :description="emptyText" />

        <div v-else class="diagnostics-list">
          <div
            v-for="(diagnostic, index) in editorStore.filteredDiagnostics"
            :key="index"
            :class="['diagnostic-item', `status-${itemStatus(diagnostic)}`]"
            @click="$emit('goto', diagnostic.range.start.line + 1, diagnostic.range.start.character + 1)"
          >
            <span :class="['severity-icon', getSeverityClass(diagnostic.severity)]">
              <ExclamationCircleOutlined v-if="diagnostic.severity === 1" />
              <WarningOutlined v-else-if="diagnostic.severity === 2" />
              <InfoCircleOutlined v-else />
            </span>
            <span class="diagnostic-message">{{ diagnostic.message }}</span>
            <span v-if="statusTag(diagnostic)" :class="['status-tag', `tag-${itemStatus(diagnostic)}`]">
              {{ statusTag(diagnostic) }}
            </span>
            <span class="diagnostic-location">
              [Ln {{ diagnostic.range.start.line + 1 }}, Col {{ diagnostic.range.start.character + 1 }}]
            </span>
            <span v-if="diagnostic.code" class="diagnostic-code">{{ diagnostic.code }}</span>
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
  HistoryOutlined,
  ClockCircleOutlined,
  RollbackOutlined,
} from '@ant-design/icons-vue'
import { useEditorStore, type DiagnosticFilter } from '@/stores/editor'
import type { Diagnostic } from '@/api/websocket'

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'goto', line: number, column: number): void
  (e: 'requestHistory'): void
}>()

const editorStore = useEditorStore()

const showHistory = ref(false)

const currentCount = computed(() => editorStore.activeEntry?.diagnostics.length ?? 0)

const filters = computed<{ key: DiagnosticFilter; label: string; count: number }[]>(() => [
  { key: 'all', label: '全部', count: currentCount.value },
  { key: 'added', label: '新增', count: editorStore.addedDiagnostics.length },
  { key: 'removed', label: '消失', count: editorStore.removedDiagnostics.length },
  { key: 'persisting', label: '仍存在', count: editorStore.persistingDiagnostics.length },
])

const emptyText = computed(() => {
  switch (editorStore.diagnosticFilter) {
    case 'added':
      return '没有新增问题'
    case 'removed':
      return '没有消失的问题'
    case 'persisting':
      return '没有遗留问题'
    default:
      return '未检测到问题'
  }
})

function formatTime(timestamp: string): string {
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) return timestamp
  return date.toLocaleTimeString('zh-CN', { hour12: false })
}

function triggerLabel(trigger?: string): string {
  switch (trigger) {
    case 'didOpen':
      return '打开'
    case 'didChange':
      return '变更'
    case 'setDialect':
      return '切换方言'
    default:
      return trigger ?? '检查'
  }
}

function itemStatus(diagnostic: Diagnostic): 'added' | 'removed' | 'persisting' | 'none' {
  if (editorStore.diagnosticFilter === 'removed') return 'removed'
  if (editorStore.diagnosticFilter === 'added') return 'added'
  if (editorStore.diagnosticFilter === 'persisting') return 'persisting'
  return editorStore.getDiagnosticStatus(diagnostic) ?? 'none'
}

function statusTag(diagnostic: Diagnostic): string {
  switch (itemStatus(diagnostic)) {
    case 'added':
      return '新增'
    case 'removed':
      return '消失'
    case 'persisting':
      return '仍存在'
    default:
      return ''
  }
}

function toggleHistory() {
  showHistory.value = !showHistory.value
  if (showHistory.value) {
    emit('requestHistory')
  }
}

function selectHistory(version: number) {
  editorStore.viewHistoryEntry(version)
  showHistory.value = false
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

.panel-time {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: $text-secondary;
  font-size: $font-size-sm;
  font-family: $font-family-code;
}

.panel-version {
  color: $text-secondary;
  font-size: $font-size-sm;
  font-family: $font-family-code;
}

.panel-spacer {
  flex: 1;
}

.history-active {
  color: $primary-color;
}

.history-banner {
  display: flex;
  align-items: center;
  gap: $spacing-xs;
  padding: $spacing-xs $spacing-md;
  font-size: $font-size-sm;
  color: $primary-color;
  background-color: rgba(22, 119, 255, 0.08);
  border-bottom: 1px solid $border-color-light;
}

.filter-bar {
  display: flex;
  align-items: center;
  gap: $spacing-xs;
  padding: $spacing-xs $spacing-md;
  background-color: $bg-card;
  border-bottom: 1px solid $border-color-light;
}

.filter-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px $spacing-sm;
  font-size: $font-size-sm;
  color: $text-secondary;
  background: none;
  border: 1px solid $border-color;
  border-radius: $border-radius-sm;
  cursor: pointer;
  transition: all $transition-fast;

  &:hover {
    color: $primary-color;
    border-color: $primary-color;
  }

  &.active {
    color: $text-inverse;
    background-color: $primary-color;
    border-color: $primary-color;
  }

  &.filter-added.active {
    background-color: $success-color;
    border-color: $success-color;
  }

  &.filter-removed.active {
    background-color: $error-color;
    border-color: $error-color;
  }

  &.filter-persisting.active {
    background-color: $warning-color;
    border-color: $warning-color;
  }
}

.filter-count {
  font-weight: 600;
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

  &.status-added {
    background-color: rgba(82, 196, 26, 0.08);
  }

  &.status-removed .diagnostic-message {
    color: $error-color;
    text-decoration: line-through;
  }

  &.status-persisting {
    background-color: rgba(250, 173, 26, 0.08);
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

.status-tag {
  flex-shrink: 0;
  padding: 0 $spacing-xs;
  font-size: 11px;
  border-radius: $border-radius-sm;
  color: $text-inverse;

  &.tag-added {
    background-color: $success-color;
  }

  &.tag-removed {
    background-color: $error-color;
  }

  &.tag-persisting {
    background-color: $warning-color;
  }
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

.history-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.history-item {
  display: flex;
  align-items: center;
  gap: $spacing-sm;
  padding: $spacing-sm $spacing-md;
  font-size: $font-size-sm;
  color: $text-primary;
  border-radius: $border-radius-sm;
  cursor: pointer;
  transition: background-color $transition-fast;

  &:hover {
    background-color: $bg-base;
  }

  &.current {
    background-color: rgba(22, 119, 255, 0.08);
  }
}

.history-version {
  flex-shrink: 0;
  font-family: $font-family-code;
  font-weight: 600;
  color: $primary-color;
}

.history-time {
  flex-shrink: 0;
  color: $text-secondary;
  font-family: $font-family-code;
}

.history-trigger {
  flex-shrink: 0;
  padding: 0 $spacing-xs;
  background-color: $bg-base;
  border-radius: $border-radius-sm;
  color: $text-secondary;
}

.history-dialect {
  flex-shrink: 0;
  color: $text-secondary;
}

.history-count {
  margin-left: auto;
  flex-shrink: 0;
  color: $text-secondary;
}
</style>

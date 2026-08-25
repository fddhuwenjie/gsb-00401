<template>
  <div class="diagnostics-panel">
    <div class="panel-header">
      <span class="panel-title">问题</span>
      <span class="panel-count">{{ visibleCount }}</span>
      <span v-if="editorStore.formattedTimestamp" class="panel-time" :title="`版本 v${editorStore.diagnosticVersion} · ${editorStore.diagnosticTimestamp}`">
        <ClockCircleOutlined />
        {{ editorStore.formattedTimestamp }}
      </span>
      <span class="panel-spacer"></span>
      <a-button type="text" size="small" @click="toggleHistory" :class="{ 'is-active': showHistory }">
        <HistoryOutlined />
      </a-button>
      <a-button type="text" size="small" @click="$emit('close')">
        <CloseOutlined />
      </a-button>
    </div>

    <div class="panel-filters">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        class="filter-tab"
        :class="[`filter-${tab.key}`, { active: editorStore.activeFilter === tab.key }]"
        @click="editorStore.setFilter(tab.key)"
      >
        <span class="filter-label">{{ tab.label }}</span>
        <span class="filter-count">{{ tab.count }}</span>
      </button>
    </div>

    <div class="panel-content">
      <a-empty
        v-if="editorStore.sortedDiagnostics.length === 0"
        :description="emptyDescription"
      />

      <div v-else class="diagnostics-list">
        <div
          v-for="(diagnostic, index) in editorStore.sortedDiagnostics"
          :key="index"
          class="diagnostic-item"
          :class="`category-${getCategory(diagnostic)}`"
          @click="$emit('goto', diagnostic.range.start.line + 1, diagnostic.range.start.character + 1)"
        >
          <span :class="['severity-icon', getSeverityClass(diagnostic.severity)]">
            <ExclamationCircleOutlined v-if="diagnostic.severity === 1" />
            <WarningOutlined v-else-if="diagnostic.severity === 2" />
            <InfoCircleOutlined v-else />
          </span>
          <span class="diagnostic-message">{{ diagnostic.message }}</span>
          <span class="diagnostic-location">
            [Ln {{ diagnostic.range.start.line + 1 }}, Col {{ diagnostic.range.start.character + 1 }}]
          </span>
          <span v-if="diagnostic.code" class="diagnostic-code">{{ diagnostic.code }}</span>
          <span v-if="getCategory(diagnostic) !== 'all'" :class="['category-badge', `badge-${getCategory(diagnostic)}`]">
            {{ categoryLabel(getCategory(diagnostic)) }}
          </span>
        </div>
      </div>
    </div>

    <transition name="slide-down">
      <div v-if="showHistory" class="panel-history">
        <div class="history-header">
          <span>历史记录（最近 {{ editorStore.diagnosticHistory.length }} 次）</span>
        </div>
        <div v-if="editorStore.diagnosticHistory.length === 0" class="history-empty">
          暂无历史记录
        </div>
        <div v-else class="history-list">
          <div
            v-for="entry in editorStore.diagnosticHistory"
            :key="entry.version"
            class="history-item"
            :class="{ current: entry.version === editorStore.diagnosticVersion }"
          >
            <span class="history-version">v{{ entry.version }}</span>
            <span class="history-time">{{ formatHistoryTime(entry.timestamp) }}</span>
            <span class="history-count">{{ entry.count }} 个问题</span>
          </div>
        </div>
      </div>
    </transition>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  CloseOutlined,
  ExclamationCircleOutlined,
  WarningOutlined,
  InfoCircleOutlined,
  ClockCircleOutlined,
  HistoryOutlined,
} from '@ant-design/icons-vue'
import { useEditorStore, type DiagnosticFilter } from '@/stores/editor'
import type { Diagnostic } from '@/api/websocket'

defineEmits<{
  (e: 'close'): void
  (e: 'goto', line: number, column: number): void
}>()

const editorStore = useEditorStore()
const showHistory = ref(false)

const tabs = computed(() => [
  { key: 'all' as DiagnosticFilter, label: '全部', count: editorStore.diagnostics.length },
  { key: 'added' as DiagnosticFilter, label: '新增', count: editorStore.addedCount },
  { key: 'removed' as DiagnosticFilter, label: '消失', count: editorStore.removedCount },
  { key: 'persisting' as DiagnosticFilter, label: '仍存在', count: editorStore.persistingCount },
])

const visibleCount = computed(() => editorStore.sortedDiagnostics.length)

const emptyDescription = computed(() => {
  switch (editorStore.activeFilter) {
    case 'added':
      return '没有新增问题'
    case 'removed':
      return '没有消失的问题'
    case 'persisting':
      return '没有仍然存在的问题'
    default:
      return '未检测到问题'
  }
})

function toggleHistory() {
  showHistory.value = !showHistory.value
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

function getCategory(diagnostic: Diagnostic): DiagnosticFilter {
  return editorStore.getDiagnosticCategory(diagnostic)
}

function categoryLabel(category: DiagnosticFilter): string {
  switch (category) {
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

function formatHistoryTime(timestamp: string): string {
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) return timestamp
  return date.toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })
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
  font-size: $font-size-sm;
  color: $text-secondary;
}

.panel-spacer {
  flex: 1;
}

.panel-filters {
  display: flex;
  gap: 2px;
  padding: $spacing-xs $spacing-sm;
  background-color: $bg-card;
  border-bottom: 1px solid $border-color-light;
}

.filter-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  font-size: $font-size-sm;
  color: $text-secondary;
  background: transparent;
  border: none;
  border-radius: $border-radius-sm;
  cursor: pointer;
  transition: all $transition-fast;

  &:hover {
    background-color: $bg-base;
  }

  &.active {
    background-color: $bg-base;
    color: $text-primary;
    font-weight: 600;
  }

  .filter-count {
    padding: 0 6px;
    font-size: 11px;
    border-radius: 8px;
    background-color: $bg-base;
    color: $text-secondary;
  }

  &.filter-all.active .filter-count {
    background-color: $primary-color;
    color: $text-inverse;
  }

  &.filter-added .filter-count {
    color: $success-color;
  }

  &.filter-added.active {
    color: $success-color;
  }

  &.filter-removed .filter-count {
    color: $error-color;
  }

  &.filter-removed.active {
    color: $error-color;
  }

  &.filter-persisting .filter-count {
    color: $warning-color;
  }

  &.filter-persisting.active {
    color: $warning-color;
  }
}

.panel-content {
  flex: 1;
  overflow-y: auto;
  padding: $spacing-sm;
  min-height: 0;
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
  border-left: 3px solid transparent;

  &:hover {
    background-color: $bg-base;
  }

  &.category-added {
    border-left-color: $success-color;
  }

  &.category-removed {
    border-left-color: $error-color;
  }

  &.category-persisting {
    border-left-color: $warning-color;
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

.category-badge {
  flex-shrink: 0;
  padding: 0 6px;
  font-size: 11px;
  border-radius: $border-radius-sm;
  line-height: 18px;

  &.badge-added {
    background-color: rgba(82, 196, 26, 0.12);
    color: $success-color;
  }

  &.badge-removed {
    background-color: rgba(255, 77, 79, 0.12);
    color: $error-color;
  }

  &.badge-persisting {
    background-color: rgba(250, 173, 26, 0.12);
    color: $warning-color;
  }
}

.panel-history {
  flex-shrink: 0;
  max-height: 160px;
  overflow-y: auto;
  border-top: 1px solid $border-color-light;
  background-color: $bg-base;
}

.history-header {
  padding: $spacing-xs $spacing-md;
  font-size: 11px;
  color: $text-secondary;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.history-empty {
  padding: $spacing-sm $spacing-md;
  font-size: $font-size-sm;
  color: $text-disabled;
}

.history-list {
  display: flex;
  flex-direction: column;
}

.history-item {
  display: flex;
  align-items: center;
  gap: $spacing-sm;
  padding: $spacing-xs $spacing-md;
  font-size: $font-size-sm;
  color: $text-secondary;

  &.current {
    color: $text-primary;
    background-color: rgba(22, 119, 255, 0.06);
  }
}

.history-version {
  font-family: $font-family-code;
  font-weight: 600;
  min-width: 32px;
}

.history-time {
  flex: 1;
  font-family: $font-family-code;
}

.history-count {
  color: $text-secondary;
}

.slide-down-enter-active,
.slide-down-leave-active {
  transition: all 0.2s ease;
}

.slide-down-enter-from,
.slide-down-leave-to {
  max-height: 0;
  opacity: 0;
}
</style>

<template>
  <div class="diagnostics-panel">
    <div class="panel-header">
      <span class="panel-title">问题</span>
      <span class="panel-count">{{ editorStore.diagnostics.length }}</span>
      <span v-if="editorStore.diagnosticsCreatedAt" class="panel-time">
        {{ formatTime(editorStore.diagnosticsCreatedAt) }}
      </span>
      <a-button
        type="text"
        size="small"
        :class="{ 'view-toggle-active': showComparison }"
        @click="showComparison = !showComparison"
      >
        {{ showComparison ? '当前问题' : '版本对比' }}
      </a-button>
      <a-button type="text" size="small" @click="$emit('close')">
        <CloseOutlined />
      </a-button>
    </div>

    <!-- Comparison summary bar -->
    <div v-if="comparison" class="comparison-bar">
      <span class="cmp-chip cmp-added">新增 {{ comparison.added.length }}</span>
      <span class="cmp-chip cmp-removed">消失 {{ comparison.removed.length }}</span>
      <span class="cmp-chip cmp-persisted">仍存在 {{ comparison.persisted.length }}</span>
      <span v-if="comparison.has_previous && comparison.previous_created_at" class="cmp-prev-time">
        上一版本：{{ formatTime(comparison.previous_created_at) }}
      </span>
      <span v-else class="cmp-prev-time">无历史版本可比较</span>
    </div>

    <div class="panel-content">
      <!-- Comparison view -->
      <template v-if="showComparison">
        <a-empty v-if="!comparison" description="暂无对比数据" />
        <template v-else>
          <DiagnosticGroup
            title="新增问题"
            group-class="group-added"
            :items="comparison.added"
            @goto="onGoto"
          />
          <DiagnosticGroup
            title="已消失问题"
            group-class="group-removed"
            :items="comparison.removed"
            :muted="true"
            @goto="onGoto"
          />
          <DiagnosticGroup
            title="仍存在问题"
            group-class="group-persisted"
            :items="comparison.persisted"
            @goto="onGoto"
          />
        </template>
      </template>

      <!-- Current diagnostics view -->
      <template v-else>
        <a-empty v-if="editorStore.diagnostics.length === 0" description="未检测到问题" />

        <div v-else class="diagnostics-list">
          <div
            v-for="(diagnostic, index) in editorStore.sortedDiagnostics"
            :key="index"
            class="diagnostic-item"
            @click="onGoto(diagnostic.range.start.line + 1, diagnostic.range.start.character + 1)"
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
          </div>
        </div>
      </template>

      <!-- History timeline -->
      <div v-if="editorStore.history.length > 0" class="history-section">
        <div class="history-title">诊断历史（最近 {{ editorStore.history.length }} 次）</div>
        <div
          v-for="snapshot in reversedHistory"
          :key="snapshot.sequence"
          class="history-item"
          :class="{ 'history-current': snapshot.sequence === editorStore.currentSequence }"
        >
          <span class="history-seq">#{{ snapshot.sequence }}</span>
          <span class="history-time">{{ formatTime(snapshot.created_at) }}</span>
          <span class="history-dialect">{{ snapshot.dialect }}</span>
          <span class="history-count">{{ snapshot.diagnostic_count }} 个问题</span>
        </div>
      </div>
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
} from '@ant-design/icons-vue'
import { useEditorStore } from '@/stores/editor'
import DiagnosticGroup from '@/components/DiagnosticGroup.vue'

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'goto', line: number, column: number): void
}>()

const editorStore = useEditorStore()
const showComparison = ref(false)

const comparison = computed(() => editorStore.comparison)

const reversedHistory = computed(() => [...editorStore.history].reverse())

function onGoto(line: number, column: number) {
  emit('goto', line, column)
}

function formatTime(ts: number | null | undefined): string {
  if (!ts) return ''
  // Backend timestamps are seconds (time.time()).
  const date = new Date(ts * 1000)
  return date.toLocaleTimeString()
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
  font-size: 11px;
  color: $text-secondary;
  font-family: $font-family-code;
}

.view-toggle-active {
  color: $primary-color;
  font-weight: 600;
}

.comparison-bar {
  display: flex;
  align-items: center;
  gap: $spacing-sm;
  padding: $spacing-xs $spacing-md;
  border-bottom: 1px solid $border-color;
  flex-wrap: wrap;
}

.cmp-chip {
  padding: 0 $spacing-sm;
  font-size: 11px;
  border-radius: $border-radius-sm;
}

.cmp-added {
  background-color: rgba(82, 196, 26, 0.15);
  color: #52c41a;
}

.cmp-removed {
  background-color: rgba(140, 140, 140, 0.15);
  color: $text-secondary;
}

.cmp-persisted {
  background-color: rgba(250, 173, 20, 0.15);
  color: $warning-color;
}

.cmp-prev-time {
  margin-left: auto;
  font-size: 11px;
  color: $text-secondary;
  font-family: $font-family-code;
}

.history-section {
  margin-top: $spacing-md;
  border-top: 1px dashed $border-color;
  padding-top: $spacing-sm;
}

.history-title {
  font-size: $font-size-sm;
  font-weight: 600;
  color: $text-secondary;
  margin-bottom: $spacing-xs;
}

.history-item {
  display: flex;
  align-items: center;
  gap: $spacing-sm;
  padding: 2px $spacing-md;
  font-size: 11px;
  color: $text-secondary;
  font-family: $font-family-code;

  &.history-current {
    color: $text-primary;
    font-weight: 600;
  }
}

.history-seq {
  min-width: 32px;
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

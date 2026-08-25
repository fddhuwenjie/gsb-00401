<template>
  <div class="diagnostic-group" :class="groupClass">
    <div class="group-header">
      <span class="group-title">{{ title }}</span>
      <span class="group-count">{{ items.length }}</span>
    </div>
    <div v-if="items.length > 0" class="group-list">
      <div
        v-for="(diagnostic, index) in items"
        :key="index"
        class="diagnostic-item"
        :class="{ muted }"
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
      </div>
    </div>
    <div v-else class="group-empty">无</div>
  </div>
</template>

<script setup lang="ts">
import {
  ExclamationCircleOutlined,
  WarningOutlined,
  InfoCircleOutlined,
} from '@ant-design/icons-vue'
import type { Diagnostic } from '@/api/websocket'

withDefaults(
  defineProps<{
    title: string
    items: Diagnostic[]
    groupClass?: string
    muted?: boolean
  }>(),
  {
    groupClass: '',
    muted: false,
  }
)

defineEmits<{
  (e: 'goto', line: number, column: number): void
}>()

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

.diagnostic-group {
  margin-bottom: $spacing-sm;
}

.group-header {
  display: flex;
  align-items: center;
  gap: $spacing-sm;
  padding: $spacing-xs $spacing-md;
  font-size: $font-size-sm;
  font-weight: 600;
  color: $text-primary;
}

.group-count {
  padding: 0 $spacing-xs;
  font-size: 11px;
  background-color: $bg-base;
  border-radius: 8px;
  color: $text-secondary;
}

.group-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.group-empty {
  padding: 0 $spacing-md $spacing-xs;
  font-size: 11px;
  color: $text-secondary;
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

  &.muted {
    opacity: 0.6;
    text-decoration: line-through;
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

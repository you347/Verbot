<script setup lang="ts">
/**
 * 本文件用途：P1-A 完成摘要「验证结果」列表。
 * 只渲染由真实命令步骤 / verification_result 派生的条目；「未验证」使用等待色，
 * 绝不把缺少记录的情况画成通过（绿色）。
 */
import type { CompletionVerificationItem } from './completionSummary'

withDefaults(
  defineProps<{
    items?: CompletionVerificationItem[]
  }>(),
  { items: () => [] }
)
</script>

<template>
  <ul class="csum-verify" data-completion-verifications>
    <li
      v-for="item in items"
      :key="item.key"
      class="csum-verify__row"
      :class="`is-${item.tone}`"
      data-verification-item
      :data-tone="item.tone"
    >
      <span class="csum-verify__icon" aria-hidden="true">
        <svg
          v-if="item.tone === 'verified'"
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.2"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d="m5 12 4.5 4.5L19 7" />
        </svg>
        <svg
          v-else-if="item.tone === 'failed'"
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.2"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d="M6 6l12 12M18 6 6 18" />
        </svg>
        <svg
          v-else-if="item.tone === 'skipped'"
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.2"
          stroke-linecap="round"
        >
          <path d="M6 12h12" />
        </svg>
        <svg
          v-else
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <circle cx="12" cy="12" r="9" />
          <path d="M12 8v5" />
          <path d="M12 16h.01" />
        </svg>
      </span>
      <span class="csum-verify__label">{{ item.label }}</span>
      <span class="csum-verify__result">{{ item.result }}</span>
      <span v-if="item.detail" class="csum-verify__detail" :title="item.detail">{{ item.detail }}</span>
    </li>
  </ul>
</template>

<style scoped>
.csum-verify {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.csum-verify__row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  min-height: 24px;
  font-size: 13px;
  line-height: 20px;
}
.csum-verify__icon {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  color: var(--text-3);
}
.csum-verify__row.is-verified .csum-verify__icon {
  color: var(--st-done);
}
.csum-verify__row.is-failed .csum-verify__icon,
.csum-verify__row.is-failed .csum-verify__result {
  color: var(--st-error);
}
.csum-verify__row.is-unverified .csum-verify__icon,
.csum-verify__row.is-unverified .csum-verify__result {
  color: var(--st-waiting);
}
.csum-verify__row.is-skipped .csum-verify__icon,
.csum-verify__row.is-skipped .csum-verify__result {
  color: var(--text-3);
}
.csum-verify__label {
  flex: none;
  color: var(--text-2);
}
.csum-verify__result {
  flex: none;
  font-weight: var(--fw-medium, 500);
  color: var(--text);
}
.csum-verify__detail {
  min-width: 0;
  max-width: min(460px, 100%);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
}
</style>

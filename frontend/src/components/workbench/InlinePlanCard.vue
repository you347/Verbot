<script setup lang="ts">
/**
 * 本文件用途：工作台内联计划卡（Wave 2）—— 当前任务的待确认计划就地确认，不再用全屏弹窗打断阅读。
 * 依据：
 *   - contracts/ws/events.md 5.5 plan_review（含 plan_hash / plan_version）与 5.11 plan_updated；
 *   - contracts/openapi/java-api.yaml#taskConfirmPlan（三决策 + expected_plan_hash，陈旧 → 409 plan_stale）；
 *   - 既有实现：PlanReviewDialog.vue（非工作台仍用它）。
 *
 * 主要责任：
 *   1. 数据源两级：
 *      a) 优先 `task_store.plan_review`（实时事件，按当前 header.id 过滤）；
 *      b) 没有实时事件时（刷新 / 重连后），用 `task_store.current_task`（TaskDetail）恢复：
 *         status ∈ {planning, waiting_input} 且 plan_steps 非空；hash/version 缺失（旧任务）时
 *         仍显示计划，但不展示 hash/version、确认时不带 expected_plan_hash。
 *   2. 展示：标题 / 版本 / 短 hash / 步骤（order + description + tool）/ 意见输入；
 *   3. 动作：拒绝计划 / 修改计划 / 确认执行；编辑态：放弃修改 / 保存计划 / 保存并确认；
 *   4. 409 plan_stale → 「计划已更新，请重新确认」，取到新计划前禁止用旧计划执行；
 *      plan_updated → 整体替换计划（store 已替换）+ 提示重新确认。
 *
 * 接线方式（测试据此写）：
 *   - 状态机全部在 `usePlanReview.ts`（与弹窗同一套），本组件只做取数与渲染；
 *   - 动作直接调用 composable → task store（confirmPlan / fetchTaskDetail），
 *     父级 ConversationPanel 保持只读；
 *   - 不新增后端读接口：恢复只用既有 GET /tasks/{id} 的 plan_steps / plan_hash / plan_version。
 */
import { computed, ref, watch } from 'vue'
import { useTaskStore } from '@/stores/task'
import type { PlanReviewEventData } from '@/ws/client'
import { plan_from_detail, usePlanReview } from './usePlanReview'

const props = withDefaults(
  defineProps<{
    /** 当前任务（会话头 header.id）；null 表示没有选中任务 */
    task_id?: number | null
  }>(),
  { task_id: null }
)

const task_store = useTaskStore()

/** 可从 TaskDetail 恢复计划的任务状态（计划可确认/可改的窗口） */
const RESTORE_STATUSES = ['planning', 'waiting_input']

/** 无实时事件时从 TaskDetail 恢复的待确认计划（hash/version 不全时为空） */
const restored = ref<PlanReviewEventData | null>(null)

watch(
  () => [
    props.task_id,
    task_store.current_task?.id,
    task_store.current_task?.status,
    task_store.current_task?.plan_hash,
    task_store.current_task?.plan_version,
    task_store.current_task?.plan_steps
  ],
  () => {
    const detail = task_store.current_task
    const id = props.task_id
    if (id == null || !detail || detail.id !== id) {
      restored.value = null
      return
    }
    if (!RESTORE_STATUSES.includes(String(detail.status))) {
      restored.value = null
      return
    }
    // hash/version 缺失（旧任务）也恢复；卡片自行隐藏 hash/version，确认不带 expected hash。
    restored.value = plan_from_detail(detail)
  },
  { immediate: true }
)

/** 实时事件里的本任务计划（其他任务的 plan_review 不串到本卡） */
const live = computed<PlanReviewEventData | null>(() => {
  const pending = task_store.plan_review
  const id = props.task_id
  return pending && id != null && pending.task_id === id ? pending : null
})

/** 「计划已更新」只属于本任务的 plan_updated（其他任务的提示不串台） */
const live_updated = computed(() => live.value !== null && task_store.plan_updated)

/** 计划来源：实时事件优先，其次 TaskDetail 恢复 */
const source = computed<PlanReviewEventData | null>(
  () =>
    live.value ??
    (restored.value && restored.value.task_id === props.task_id ? restored.value : null)
)

/**
 * Plan 模式只读计划：只展示，不提供「拒绝 / 修改 / 确认」。
 * 新事件带 readonly；旧任务/恢复路径用 command_mode === 'plan' 兜底。
 */
const readonly = computed(
  () =>
    source.value?.readonly === true ||
    task_store.current_task?.command_mode === 'plan'
)

const review = usePlanReview({  plan: source,
  updated: live_updated,
  /** 写回：恢复缓存始终更新；实时来源（store.plan_review）同步刷新 hash，避免二次确认仍用旧 hash */
  apply: (next) => {
    restored.value = next
    if (task_store.plan_review && task_store.plan_review.task_id === next.task_id) {
      task_store.plan_review = next
    }
  },
  /** 决策成功后 store 已清 plan_review；恢复缓存也要跟着消失，避免旧计划残留 */
  clear: () => {
    restored.value = null
  },
  /** 409 / 决策后只拉既有任务详情（不新增读接口、不轮询） */
  refresh: async (task_id: number) => {
    await task_store.fetchTaskDetail(task_id)
  }
})

const {
  plan,
  plan_version,
  plan_hash,
  plan_hash_short,
  submitting,
  editing,
  draft,
  inline_error,
  instruction,
  needs_reconfirm,
  plan_blocked,
  total,
  can_remove,
  lock_hint,
  start_edit,
  cancel_edit,
  add_step,
  remove_step,
  save_plan,
  submit_decision
} = review

/** 意见输入框 id 按任务区分（同页不会出现两张同任务计划卡） */
const instruction_id = computed(() => `inline-plan-instruction-${props.task_id ?? 'none'}`)
</script>

<template>
  <section v-if="plan && !readonly" class="ip" data-inline-plan aria-label="待确认计划">
    <header class="ip__head">
      <span class="ip__title">计划确认</span>
      <span class="ip__task mono">任务 № {{ plan.task_id }}</span>
      <span v-if="plan_version !== null" class="ip__tag" data-inline-plan-version>v{{ plan_version }}</span>
      <span v-if="plan_hash_short" class="ip__hash mono" :title="plan_hash" data-inline-plan-hash>
        #{{ plan_hash_short }}
      </span>
      <span v-if="editing" class="ip__tag">编辑中</span>
    </header>

    <p class="ip__intro">
      Agent 已生成执行计划。<b>确认</b>后开始逐步执行，<b>拒绝</b>则终止本次任务。
      <template v-if="!editing">如需调整，可先<b>修改计划</b>。</template>
    </p>

    <!-- plan_updated / 409 plan_stale：整体替换后需重新确认，旧计划不得直接执行 -->
    <p v-if="needs_reconfirm" class="ip__note ip__note--updated" data-inline-plan-updated>
      计划已更新，请重新确认（旧计划不能直接执行）。
    </p>

    <p v-if="lock_hint" class="ip__note">{{ lock_hint }}</p>

    <div class="ip__plan">
      <div class="ip__plan-head">
        <span>执行步骤</span>
        <span>{{ total }} 步</span>
      </div>

      <!-- 只读态 -->
      <template v-if="!editing">
        <div
          v-for="(step, i) in plan.steps"
          :key="`${step.order}-${i}`"
          class="ip__step"
          data-inline-plan-step
        >
          <span class="ip__step-no mono">{{ String(i + 1).padStart(2, '0') }}</span>
          <div class="ip__step-body">
            <div class="ip__step-desc">{{ step.description }}</div>
            <div class="ip__step-meta">
              <span v-if="step.tool && step.tool !== 'none'" class="ip__step-tool mono">{{ step.tool }}</span>
              <span class="ip__step-seq">步骤 {{ step.order }} / {{ total }}</span>
            </div>
          </div>
        </div>
      </template>

      <!-- 编辑态：改描述、改工具、增删步骤 -->
      <template v-else>
        <div v-for="(step, i) in draft" :key="`draft-${i}`" class="ip__edit-row">
          <span class="ip__step-no mono">{{ String(i + 1).padStart(2, '0') }}</span>
          <div class="ip__edit-fields">
            <textarea
              v-model="step.description"
              class="ip__input ip__input--desc"
              rows="2"
              placeholder="这一步要做什么（必填）"
              data-inline-plan-desc
            />
            <input
              v-model="step.tool"
              class="ip__input ip__input--tool"
              placeholder="预期工具（不需要工具时填 none）"
              data-inline-plan-tool
            />
          </div>
          <button
            type="button"
            class="ip__remove"
            data-inline-plan-remove
            :disabled="!can_remove"
            :title="can_remove ? '删除这一步' : '至少保留一步'"
            aria-label="删除这一步"
            @click="remove_step(i)"
          >
            ×
          </button>
        </div>
        <button type="button" class="ip__add" data-inline-plan-add @click="add_step">
          ＋ 添加一步
        </button>
      </template>

      <div v-if="!total" class="ip__empty">计划为空（运行时未返回步骤）</div>
    </div>

    <!-- 可选意见（拒绝原因 / 修改说明），随决策透传 -->
    <div class="ip__opinion">
      <label class="ip__opinion-label" :for="instruction_id">意见（可选）</label>
      <input
        :id="instruction_id"
        v-model="instruction"
        class="ip__input"
        maxlength="500"
        placeholder="拒绝原因 / 修改说明，例如：改成只读，不要写盘"
        data-inline-plan-instruction
      />
    </div>

    <p v-if="inline_error" class="ip__error" data-inline-plan-error>{{ inline_error }}</p>

    <div class="ip__acts">
      <template v-if="!editing">
        <button
          type="button"
          class="ip__btn ip__btn--reject"
          data-inline-plan-decide="reject"
          :disabled="submitting"
          @click="submit_decision('reject')"
        >
          拒绝计划
        </button>
        <button
          type="button"
          class="ip__btn"
          data-inline-plan-decide="edit"
          :disabled="submitting || plan_blocked"
          @click="start_edit"
        >
          修改计划
        </button>
        <button
          type="button"
          class="ip__btn ip__btn--primary"
          data-inline-plan-decide="approve"
          :disabled="submitting || plan_blocked"
          @click="submit_decision('approve')"
        >
          {{ submitting ? '提交中…' : '确认执行' }}
        </button>
      </template>
      <template v-else>
        <button
          type="button"
          class="ip__btn"
          data-inline-plan-decide="cancel"
          :disabled="submitting"
          @click="cancel_edit"
        >
          放弃修改
        </button>
        <button
          type="button"
          class="ip__btn"
          data-inline-plan-decide="save"
          :disabled="submitting"
          @click="save_plan"
        >
          保存计划
        </button>
        <button
          type="button"
          class="ip__btn ip__btn--primary"
          data-inline-plan-decide="edit_confirm"
          :disabled="submitting || plan_blocked"
          @click="submit_decision('edit')"
        >
          保存并确认
        </button>
      </template>
    </div>
  </section>
</template>

<style scoped>
/* 内联卡：不用遮罩，占用会话流末尾，随消息滚动 */
.ip {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  padding: var(--sp-3);
  border-radius: var(--radius-lg, 12px);
  border: 1px solid color-mix(in srgb, var(--accent, #4f7cff) 38%, transparent);
  background: color-mix(in srgb, var(--accent, #4f7cff) 6%, var(--surface, #262626));
}

.ip__head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
}
.ip__title {
  font-size: var(--fs-sm, 13px);
  font-weight: var(--fw-semibold, 600);
  color: var(--text, #ececec);
}
.ip__task {
  font-size: var(--fs-micro, 11px);
  color: var(--text-3, #9b9b9b);
}
.ip__tag {
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
  font-size: var(--fs-micro, 11px);
  color: var(--text-2, #b4b4b4);
}
.ip__hash {
  font-size: var(--fs-micro, 11px);
  color: var(--text-3, #9b9b9b);
}

.ip__intro {
  margin: 0;
  font-size: var(--fs-xs, 12px);
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
}
.ip__intro b {
  font-weight: 600;
  color: var(--text, #ececec);
}

.ip__note {
  margin: 0;
  padding: 6px 10px;
  border-radius: var(--radius-md, 8px);
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.14));
  font-size: var(--fs-xs, 12px);
  color: var(--st-waiting, #e3a72f);
}
.ip__note--updated {
  background: var(--accent-tint, rgba(90, 160, 255, 0.16));
  color: var(--accent, #5aa0ff);
}

.ip__error {
  margin: 0;
  padding: 8px 10px;
  border-radius: var(--radius-md, 8px);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  font-size: var(--fs-xs, 12px);
  line-height: 1.5;
  color: var(--st-error, #ff5a47);
}

.ip__plan {
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 10px);
  background: var(--surface-2, rgba(255, 255, 255, 0.04));
  overflow: hidden;
}
.ip__plan-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 12px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: var(--fs-micro, 11px);
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}

.ip__step {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr);
  align-items: flex-start;
  gap: 8px;
  padding: 8px 12px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.ip__step:first-of-type {
  border-top: none;
}
.ip__step-no {
  padding-top: 1px;
  font-size: var(--fs-micro, 11px);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.ip__step-body {
  min-width: 0;
}
.ip__step-desc {
  font-size: var(--fs-sm, 13px);
  line-height: 1.55;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.ip__step-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 3px;
}
.ip__step-tool {
  padding: 0 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  font-size: var(--fs-micro, 11px);
  color: var(--text-2, #b4b4b4);
}
.ip__step-seq {
  font-size: var(--fs-micro, 11px);
  color: var(--text-3, #9b9b9b);
}

.ip__edit-row {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr) 28px;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 12px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.ip__edit-row:first-of-type {
  border-top: none;
}
.ip__edit-fields {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.ip__input {
  width: 100%;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface, #262626);
  font-family: inherit;
  font-size: var(--fs-xs, 12px);
  line-height: 1.5;
  color: var(--text, #ececec);
  padding: 6px 8px;
  resize: vertical;
}
.ip__input::placeholder {
  color: var(--text-3, #9b9b9b);
}
.ip__input:focus {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}
.ip__input--tool {
  max-width: 260px;
  resize: none;
}

.ip__remove {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  color: var(--text-3, #9b9b9b);
  font-size: 15px;
  line-height: 1;
  cursor: pointer;
}
.ip__remove:hover:not(:disabled) {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  color: var(--st-error, #ff5a47);
}
.ip__remove:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.ip__add {
  display: block;
  width: calc(100% - 24px);
  margin: 4px 12px 12px;
  padding: 6px 0;
  border: 1px dashed var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-md, 8px);
  background: transparent;
  font-family: inherit;
  font-size: var(--fs-xs, 12px);
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}
.ip__add:hover {
  border-color: var(--accent);
  color: var(--text, #ececec);
}

.ip__empty {
  padding: 12px;
  font-size: var(--fs-micro, 11px);
  color: var(--text-3, #9b9b9b);
}

.ip__opinion {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ip__opinion-label {
  font-size: var(--fs-micro, 11px);
  color: var(--text-3, #9b9b9b);
}

.ip__acts {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--sp-2);
}
.ip__btn {
  padding: 5px 12px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  background: var(--surface, #262626);
  color: var(--text-2, #b4b4b4);
  font-size: var(--fs-xs, 12px);
  font-weight: var(--fw-medium, 500);
  cursor: pointer;
  transition:
    color var(--dur-fast, 120ms) var(--ease-out, ease),
    border-color var(--dur-fast, 120ms) var(--ease-out, ease),
    background var(--dur-fast, 120ms) var(--ease-out, ease);
}
.ip__btn:hover:not(:disabled) {
  color: var(--text, #ececec);
  border-color: var(--border-accent, rgba(255, 255, 255, 0.28));
}
.ip__btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.ip__btn--reject {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 38%, transparent);
}
.ip__btn--reject:hover:not(:disabled) {
  background: var(--st-error-tint);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 58%, transparent);
}
.ip__btn--primary {
  color: var(--accent-contrast, #fff);
  background: var(--accent, #4f7cff);
  border-color: transparent;
}
.ip__btn--primary:hover:not(:disabled) {
  background: var(--accent-hover, #3f6cf0);
  border-color: transparent;
}

/* 触屏：计划编辑与确认按钮补到 44px 热区 */
@media (max-width: 767px), (pointer: coarse) {
  .ip__remove {
    width: 44px;
    height: 44px;
  }
  .ip__add {
    min-height: 44px;
  }
  .ip__btn {
    min-height: 44px;
  }
  .ip__input {
    font-size: 16px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .ip__btn {
    transition: none;
  }
}
</style>
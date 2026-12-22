<script setup lang="ts">
/**
 * 本文件用途：SE-6F 澄清卡（内联渲染于时间线任务卡插槽；非模态、不锁 composer）。
 * 依据契约：
 *   - contracts/ws/events.md §5.3 metadata.clarify（questions ≤3、allowOther 恒 true、
 *     resumeToken、allowOther/defaultIfSkipped、status 四态、assumptionNote?）；
 *   - contracts/openapi/java-api.yaml `POST /tasks/{task_id}/clarify`（SE-0 冻结）；
 *   - SE-5 扩展点：TaskCard `#clarify` 插槽（slot props {clarify, card, task}，本组件即插）；
 *   - SE-6F 卡动作 1：选项 + 其他补充内联 textarea + 跳过默认 + status badge + 灰禁保留。
 * 数据流：
 *   metadata.clarify → clarify store slice（applyClarify）→ 本组件只读自己的 cardId（局部重渲）；
 *   提交 → normalizeOther → buildClarifyPayload → api/clarify.postClarify → resolveClarify（只 patchCard，不 append 消息）。
 * 边界：
 *   - 无评估器（defects→gaps→routes 在 SE-6B）、无记忆回写、无新 WS 事件；
 *   - 「其他补充」是内联 textarea（非弹窗）；不选选项只填其他也可提交；
 *   - newIntents 必须显式展示「已新增需求：…」（禁静默丢弃）；
 *   - 本卡不触碰 composer/发送锁（clarify 挂起期间会话输入仍可用）。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { postClarify } from '@/api/clarify'
import { ApiError } from '@/api/request'
import {
  createResumeGuard,
  dedupeStrings,
  formatAssumptionNote,
  mapClarifyResult,
  normalizeOther,
  parseClarifyMetadata,
  MAX_CLARIFY_QUESTIONS,
  type ClarifyStatus
} from '@/utils/clarifyResume'
import { useClarifyStore, type ClarifyEntry } from '@/stores/clarify'
import type { CardState } from '@/stores/sessionCards'
import type { WorkbenchTaskCard } from './types'

const props = withDefaults(
  defineProps<{
    /** conversation_message.metadata.clarify（父级仅在非空时挂载本组件） */
    clarify?: Record<string, unknown> | null
    /** TaskCard 插槽传入的 cards 仓快照（用于兜底 taskId；可空） */
    card?: CardState | null
    /** 会话任务列表项（可空；taskId 兜底） */
    task?: WorkbenchTaskCard | null
    /**
     * 渲染形态：
     *   inline   = 时间线内联卡（默认，保留原有交互与测试契约）
     *   composer = 输入框上方的问题面板（参考图：编号选项 + 其他输入 + 跳过/提交）
     *   status   = 时间线里只显示「正在向用户提问」状态条
     */
    variant?: 'inline' | 'composer' | 'status'
  }>(),
  {
    clarify: null,
    card: null,
    task: null,
    variant: 'inline'
  }
)

const clarify_store = useClarifyStore()
const guard = createResumeGuard()

const meta = computed(() => parseClarifyMetadata(props.clarify))

/** 入态：metadata → slice + patchCard（G3 在 WS 归一化层也会调；此处兜底，reducer 幂等） */
watch(
  () => props.clarify,
  (raw) => {
    if (raw == null) return
    clarify_store.applyClarify(raw, props.task?.id ?? props.card?.taskId ?? null)
  },
  { immediate: true }
)

const entry = computed<ClarifyEntry | null>(() =>
  meta.value ? clarify_store.entry(meta.value.cardId) : null
)

/** 状态：slice 优先（提交成功后立即 resolved）；否则回落 metadata.status */
const status = computed<ClarifyStatus>(() => {
  const current = entry.value
  if (current) return current.status
  return meta.value?.status ?? 'awaiting_input'
})

const locked = computed(() => status.value !== 'awaiting_input')

const STATUS_LABELS: Record<ClarifyStatus, string> = {
  awaiting_input: '等待你的回复',
  resolved: '已确认',
  superseded: '已作废',
  expired: '已过期'
}
const status_label = computed(() => STATUS_LABELS[status.value])

/**
 * 渲染问题：存在 slice entry 时以 questionsFor 为准（V-2：已 resolved 的 slot 不再追问）；
 * 尚无 entry 时直接渲染 metadata 的问题（≤3，解析层已截断）。
 */
const questions = computed(() => {
  if (!meta.value) return []
  if (entry.value) return clarify_store.questions_for(meta.value.cardId)
  return meta.value.questions.slice(0, MAX_CLARIFY_QUESTIONS)
})

/** 状态条直接外露第一行题干：历史回放/折叠时也能看到「问的是什么」 */
const first_question = computed(() => {
  // 优先用原始 metadata：卡片已 resolved 时 questionsFor 会过滤掉已答槽位，
  // 但历史状态条仍应显示当时问过什么。
  const from_meta = meta.value?.questions?.[0]?.question ?? ''
  const from_live = questions.value[0]?.question ?? ''
  return String(from_meta || from_live).trim()
})

const expanded = ref(true)
const other_open = ref(false)
const other_text = ref('')
const other_el = ref<HTMLTextAreaElement | null>(null)
const selected = ref<Record<string, string>>({})
const submitting = ref(false)
const error_text = ref('')

const has_selection = computed(() => Object.keys(selected.value).length > 0)
const has_other_text = computed(() => other_text.value.trim().length > 0)
/** 不选选项、只填其他 textarea 也可提交（不强制选选项） */
const can_submit = computed(
  () => !locked.value && !submitting.value && (has_selection.value || has_other_text.value)
)
/** Plan 模式任务：提供明确的「切回执行模式并继续」入口（后端校验否定义并切模式） */
const can_switch_plan = computed(
  () => !locked.value && !submitting.value && props.task?.command_mode === 'plan'
)

const assumption_text = computed(() => {
  const note = entry.value?.assumptionNote || meta.value?.assumptionNote || ''
  if (!note) return ''
  return formatAssumptionNote(note, meta.value?.defaultIfSkipped ?? null)
})

const new_intents = computed(() => dedupeStrings(entry.value?.newIntents ?? []))

const task_id = computed<number | null>(
  () => entry.value?.taskId ?? props.task?.id ?? props.card?.taskId ?? null
)

function is_picked(slot: string, value: string): boolean {
  return selected.value[slot] === value
}

function pick(slot: string, value: string): void {
  if (locked.value || submitting.value) return
  const next = { ...selected.value }
  if (next[slot] === value) delete next[slot]
  else next[slot] = value
  selected.value = next
}

function toggle_other(): void {
  if (locked.value || submitting.value) return
  other_open.value = !other_open.value
  if (other_open.value) {
    void nextTick(() => other_el.value?.focus())
  }
}

/**
 * 提交 / 跳过。
 * - submit(false)：选中项 → slotPatch；其他补充 → normalizeOther（可映射补槽 / 不可映射 newIntents）；
 * - submit(true)：skip=true，后端按 defaultIfSkipped 降级续跑并记 assumptionNote；
 * - 同 resumeToken 客户端去重（guard），成功后 resolveClarify 只 patchCard（不 append 消息）。
 */
async function submit(skip: boolean, switch_plan = false): Promise<void> {
  const current = meta.value
  if (!current || locked.value || submitting.value) return
  if (!skip && !switch_plan && !can_submit.value) return
  const target_task_id = task_id.value
  if (target_task_id == null) {
    error_text.value = '缺少任务标识，暂不能提交澄清结果'
    return
  }
  const resume_token = current.resumeToken
  if (!guard.begin(resume_token)) return
  submitting.value = true
  error_text.value = ''
  try {
    const normalized = skip
      ? { slotPatch: {} as Record<string, unknown>, newIntents: [] as string[] }
      : normalizeOther(other_text.value, {
          questions: current.questions,
          slots: current.slots
        })
    const slot_patch: Record<string, unknown> = skip
      ? {}
      : { ...normalized.slotPatch, ...selected.value }
    const switch_text = switch_plan
      ? ['切回执行模式，继续按计划执行', other_text.value.trim()].filter(Boolean).join('；')
      : ''
    const wire = await postClarify(
      target_task_id,
      {
        resumeToken: resume_token,
        slotPatch: slot_patch,
        otherText: skip ? '' : switch_text || other_text.value,
        skip
      },
      { silent: true }
    )
    const result = mapClarifyResult(wire)
    // 防静默丢弃：后端 new_intents 与客户端归一化结果取并集（权威新轮创建在 SE-6B）
    const intents = dedupeStrings([...result.newIntents, ...normalized.newIntents])
    guard.succeed(resume_token)
    clarify_store.resolveClarify(current.cardId, {
      newIntents: intents,
      assumptionNote: skip
        ? formatAssumptionNote(current.assumptionNote, current.defaultIfSkipped)
        : '',
      slotPatch: slot_patch,
      skipped: skip
    })
    other_open.value = false
  } catch (error) {
    guard.fail(resume_token)
    if (error instanceof ApiError && error.code === 40901) {
      // 契约 409：resume_token 已失效 / 卡已 superseded|expired → 灰禁保留（内容不删）
      clarify_store.supersedeClarify(current.cardId)
      error_text.value = '该澄清卡已失效或已作废，请以最新状态为准'
    } else {
      error_text.value =
        error instanceof Error && error.message ? error.message : '提交失败，请重试'
    }
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <!-- 时间线状态条：交互统一移到输入框上方，时间线只保留「正在向用户提问」 -->
  <div
    v-if="meta && variant === 'status'"
    class="se-clarify-status"
    data-se-clarify-statusline
    :data-se-clarify-card-id="meta.cardId"
    :data-se-clarify-status="status"
  >
    <span class="se-clarify-status__icon" aria-hidden="true">?</span>
    <span class="se-clarify-status__text" :title="first_question || undefined">
      {{ first_question ? `提问：${first_question}` : '正在向用户提问' }}
    </span>
    <span class="se-clarify-status__badge" :class="`is-${status}`">{{ status_label }}</span>
  </div>

  <!-- 输入框上方的问题面板：编号选项 + 其他输入 + 跳过/提交 -->
  <section
    v-else-if="meta && variant === 'composer'"
    class="se-clarify se-clarify--composer"
    data-se-clarify-composer
    :data-se-clarify-card-id="meta.cardId"
    :data-se-clarify-status="status"
  >
    <p v-if="questions.length === 0" class="se-clarify__done" data-se-clarify-resolved>
      本卡问题已确认。
    </p>

    <div v-for="q in questions" :key="q.slot" class="se-clarify-cq">
      <p class="se-clarify-cq__text">{{ q.question }}</p>
      <div class="se-clarify-cq__opts">
        <button
          v-for="(opt, oi) in q.options"
          :key="opt.value"
          type="button"
          class="se-clarify-co"
          :class="{ 'is-picked': is_picked(q.slot, opt.value) }"
          :aria-pressed="is_picked(q.slot, opt.value)"
          :disabled="locked || submitting"
          @click="pick(q.slot, opt.value)"
        >
          <span class="se-clarify-co__num">{{ oi + 1 }}</span>
          <span class="se-clarify-co__label">{{ opt.label }}</span>
        </button>
      </div>
    </div>

    <!-- 其他：与参考图一致，始终展示一行输入 + 字数 -->
    <div class="se-clarify-cother">
      <span class="se-clarify-co__num">
        {{ (questions[0]?.options.length ?? 0) + 1 }}
      </span>
      <input
        v-model="other_text"
        class="se-clarify-cother__input"
        data-se-clarify-other
        maxlength="500"
        placeholder="其他，请输入"
        :disabled="locked || submitting"
      />
      <span class="se-clarify-cother__count">{{ other_text.length }}/500</span>
    </div>

    <p v-if="assumption_text" class="se-clarify__assumption" data-se-clarify-assumption>
      {{ assumption_text }}
    </p>
    <ul v-if="new_intents.length" class="se-clarify__intents" data-se-clarify-new-intents role="status">
      <li v-for="intent in new_intents" :key="intent">已新增需求：{{ intent }}</li>
    </ul>
    <p v-if="error_text" class="se-clarify__error" data-se-clarify-error>{{ error_text }}</p>

    <div class="se-clarify-cacts">
      <button
        type="button"
        class="se-clarify-cskip"
        data-se-clarify-skip
        :disabled="locked || submitting"
        @click="submit(true)"
      >跳过</button>
      <button
        v-if="can_switch_plan"
        type="button"
        class="se-clarify-csubmit se-clarify-cswitch"
        data-se-clarify-switch-plan
        @click="submit(false, true)"
      >切回执行模式并继续</button>
      <button
        type="button"
        class="se-clarify-csubmit"
        data-se-clarify-submit
        :disabled="!can_submit"
        @click="submit(false)"
      >{{ submitting ? '提交中…' : '提交' }}</button>
    </div>
  </section>

  <section
    v-else-if="meta"
    class="se-clarify"
    :class="{ 'is-inactive': locked }"
    data-se-clarify
    :data-se-clarify-card-id="meta.cardId"
    :data-se-clarify-status="status"
  >
    <div class="se-clarify__head">
      <button
        type="button"
        class="se-clarify__toggle"
        :aria-expanded="expanded"
        data-se-clarify-toggle
        @click="expanded = !expanded"
      >
        <span class="se-clarify__title">需要确认</span>
        <span class="se-clarify__badge" :class="`is-${status}`" data-se-clarify-badge>
          {{ status_label }}
        </span>
        <span class="se-clarify__arrow" :class="{ 'is-open': expanded }" aria-hidden="true">▾</span>
      </button>
    </div>

    <!-- 内容始终保留：superseded/expired 也只在 body 内灰禁，不删除（V-8 可展开） -->
    <div v-show="expanded" class="se-clarify__body" data-se-clarify-body>
      <p v-if="questions.length === 0" class="se-clarify__done" data-se-clarify-resolved>
        本卡问题已确认。
      </p>

      <div
        v-for="q in questions"
        :key="q.slot"
        class="se-clarify__q"
        :data-slot="q.slot"
      >
        <p class="se-clarify__q-text">{{ q.question }}</p>
        <div class="se-clarify__options">
          <button
            v-for="opt in q.options"
            :key="opt.value"
            type="button"
            class="se-clarify__option"
            :class="{ 'is-picked': is_picked(q.slot, opt.value) }"
            :aria-pressed="is_picked(q.slot, opt.value)"
            :disabled="locked || submitting"
            @click="pick(q.slot, opt.value)"
          >{{ opt.label }}</button>
          <!-- 每问末尾固定「其他补充…」：展开内联 textarea（非模态），allowOther 恒 true -->
          <button
            type="button"
            class="se-clarify__option se-clarify__option--other"
            data-se-clarify-other-toggle
            :data-allow-other="q.allowOther"
            :aria-expanded="other_open"
            :disabled="locked || submitting"
            @click="toggle_other"
          >{{ other_open ? '收起其他补充' : '其他补充…' }}</button>
        </div>
      </div>

      <div v-show="other_open" class="se-clarify__other">
        <textarea
          ref="other_el"
          v-model="other_text"
          class="se-clarify__textarea"
          data-se-clarify-other
          rows="2"
          :disabled="locked || submitting"
          placeholder="补充你的要求：不选选项也可以只填这里；回车/分号可分隔多条"
        />
      </div>

      <p v-if="assumption_text" class="se-clarify__assumption" data-se-clarify-assumption>
        {{ assumption_text }}
      </p>

      <ul v-if="new_intents.length" class="se-clarify__intents" data-se-clarify-new-intents role="status">
        <li v-for="intent in new_intents" :key="intent">已新增需求：{{ intent }}</li>
      </ul>

      <p v-if="error_text" class="se-clarify__error" data-se-clarify-error>{{ error_text }}</p>

      <div class="se-clarify__acts">
        <button
          v-if="can_switch_plan"
          type="button"
          class="se-clarify__switch"
          data-se-clarify-switch-plan
          @click="submit(false, true)"
        >切回执行模式并继续</button>
        <button
          type="button"
          class="se-clarify__submit"
          data-se-clarify-submit
          :disabled="!can_submit"
          @click="submit(false)"
        >{{ submitting ? '提交中…' : '提交' }}</button>
        <button
          type="button"
          class="se-clarify__skip"
          data-se-clarify-skip
          :disabled="locked || submitting"
          @click="submit(true)"
        >跳过</button>
        <span class="se-clarify__hint">待确认期间仍可继续发消息</span>
      </div>
    </div>
  </section>
</template>

<style scoped>
.se-clarify {
  border: 1px solid var(--border, var(--text-3));
  border-radius: var(--radius-md, 8px);
  background: var(--surface-2, transparent);
  color: var(--text-1, inherit);
  overflow: hidden;
}

.se-clarify.is-inactive {
  opacity: 0.62;
  filter: grayscale(0.4);
}

.se-clarify__head {
  display: flex;
  align-items: center;
}

.se-clarify__toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 0;
  padding: 7px 10px;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.se-clarify__title {
  font-size: 12px;
  font-weight: 600;
}

.se-clarify__badge {
  padding: 1px 6px;
  border-radius: var(--radius-pill, 999px);
  font-size: 11px;
  background: var(--surface-3, transparent);
  color: var(--text-3, inherit);
}

.se-clarify__badge.is-awaiting_input {
  background: var(--st-waiting-tint, transparent);
  color: var(--st-waiting, inherit);
}

.se-clarify__badge.is-resolved {
  background: var(--st-done-tint, transparent);
  color: var(--st-done, inherit);
}

.se-clarify__arrow {
  margin-left: auto;
  color: var(--text-3, inherit);
  transition: transform 160ms ease;
}

.se-clarify__arrow.is-open {
  transform: rotate(180deg);
}

.se-clarify__body {
  padding: 2px 10px 10px;
  border-top: 1px solid var(--border, var(--text-3));
}

.se-clarify__done {
  margin: 6px 0;
  font-size: 12px;
  color: var(--text-3, inherit);
}

.se-clarify__q {
  margin-top: 8px;
}

.se-clarify__q-text {
  margin: 0 0 5px;
  font-size: 12px;
  color: var(--text-1, inherit);
}

.se-clarify__options {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.se-clarify__option {
  height: 24px;
  padding: 0 10px;
  border: 1px solid var(--border, var(--text-3));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  color: var(--text-2, inherit);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease, border-color 120ms ease;
}

.se-clarify__option:hover:not(:disabled) {
  background: var(--surface-hover, transparent);
  color: var(--text-1, inherit);
}

.se-clarify__option.is-picked {
  border-color: var(--st-waiting, inherit);
  background: var(--st-waiting-tint, transparent);
  color: var(--st-waiting, inherit);
}

.se-clarify__option--other {
  border-style: dashed;
  color: var(--text-3, inherit);
}

.se-clarify__option:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.se-clarify__other {
  margin-top: 8px;
}

.se-clarify__textarea {
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  padding: 6px 8px;
  border: 1px solid var(--border, var(--text-3));
  border-radius: var(--radius-sm, 6px);
  background: var(--surface-2, transparent);
  color: var(--text-1, inherit);
  font: inherit;
  font-size: 12px;
}

.se-clarify__textarea:focus {
  outline: none;
  border-color: var(--accent, var(--text-1));
}

.se-clarify__assumption {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--st-waiting, inherit);
}

.se-clarify__intents {
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
  font-size: 12px;
  color: var(--text-2, inherit);
}

.se-clarify__intents li + li {
  margin-top: 2px;
}

.se-clarify__error {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--st-error, inherit);
}

.se-clarify__acts {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
}

.se-clarify__switch {
  border: 1px solid var(--border-strong, var(--border));
  border-radius: var(--radius-pill, 999px);
  background: var(--surface);
  color: var(--text);
  font: inherit;
  font-size: 12px;
  padding: 6px 12px;
  cursor: pointer;
}
.se-clarify__switch:hover:not(:disabled) {
  background: var(--surface-hover);
}
.se-clarify-cswitch {
  background: var(--surface);
  color: var(--text);
}
.se-clarify__submit,
.se-clarify__skip {
  height: 26px;
  padding: 0 12px;
  border-radius: var(--radius-pill, 999px);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.se-clarify__submit {
  border: 1px solid var(--st-waiting, var(--text-3));
  background: var(--st-waiting-tint, transparent);
  color: var(--st-waiting, inherit);
}

.se-clarify__skip {
  border: 1px solid var(--border, var(--text-3));
  background: transparent;
  color: var(--text-2, inherit);
}

.se-clarify__submit:disabled,
.se-clarify__skip:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

/* 触屏：选项与提交按钮补到 44px 热区；输入 16px 防 iOS 聚焦放大 */
@media (max-width: 767px), (pointer: coarse) {
  .se-clarify__option,
  .se-clarify__submit,
  .se-clarify__skip {
    height: 44px;
  }
  .se-clarify__textarea {
    font-size: 16px;
  }
}

.se-clarify__hint {
  margin-left: auto;
  font-size: 11px;
  color: var(--text-3, inherit);
}

@media (prefers-reduced-motion: reduce) {
  .se-clarify__arrow,
  .se-clarify__option {
    transition: none;
  }
}

/* ---------------- 时间线状态条（variant=status） ---------------- */
.se-clarify-status {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-width: 0;
  min-height: 24px;
  font-size: 12px;
  color: var(--text-3, inherit);
}

.se-clarify-status__text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: var(--text-2, inherit);
}

.se-clarify-status__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 16px;
  height: 16px;
  border: 1px solid var(--border, var(--text-3));
  border-radius: 50%;
  font-size: 10px;
  line-height: 1;
  color: var(--text-2, inherit);
}

.se-clarify-status__badge {
  flex: none;
  padding: 1px 7px;
  border-radius: var(--radius-pill, 999px);
  background: var(--st-waiting-tint, rgba(245, 158, 11, 0.12));
  color: var(--st-waiting);
  font-size: 11px;
  line-height: 1.5;
}

/* ---------------- 输入框上方的问题面板（variant=composer） ---------------- */
.se-clarify--composer {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  padding: var(--sp-3) var(--sp-4);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
  color: var(--text);
  overflow: hidden;
}

.se-clarify-cq__text {
  margin: 0 0 8px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text, inherit);
}

.se-clarify-cq__opts {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.se-clarify-co {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 36px;
  padding: 6px 8px;
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-2, inherit);
  font: inherit;
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
  transition: background 120ms ease, border-color 120ms ease, color 120ms ease;
}

.se-clarify-co:hover:not(:disabled) {
  background: var(--surface-hover, transparent);
  color: var(--text, inherit);
}

.se-clarify-co.is-picked {
  border-color: var(--border-strong, var(--text-3));
  background: var(--surface-hover, transparent);
  color: var(--text, inherit);
}

.se-clarify-co:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.se-clarify-co__num {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: var(--radius-sm);
  background: var(--surface-3);
  color: var(--text-3, inherit);
  font-size: 11px;
  line-height: 1;
}

.se-clarify-co__label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.se-clarify-cother {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 36px;
  padding: 0 8px;
  border-radius: var(--radius-md);
  background: var(--surface-3);
}

.se-clarify-cother__input {
  flex: 1;
  min-width: 0;
  height: 30px;
  border: none;
  background: transparent;
  color: var(--text, inherit);
  font: inherit;
  font-size: 12.5px;
}

.se-clarify-cother__input:focus {
  outline: none;
}

.se-clarify-cother__count {
  flex: none;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  color: var(--text-3, inherit);
}

.se-clarify-cacts {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 2px;
}

.se-clarify-cskip,
.se-clarify-csubmit {
  height: 32px;
  padding: 0 18px;
  border-radius: var(--radius-md);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
  transition: background 120ms ease, opacity 120ms ease;
}

.se-clarify-cskip {
  border: 1px solid var(--border, var(--text-3));
  background: transparent;
  color: var(--text-2, inherit);
}

.se-clarify-cskip:hover:not(:disabled) {
  background: var(--surface-hover, transparent);
}

.se-clarify-csubmit {
  border: none;
  background: var(--text);
  color: var(--surface);
  font-weight: 600;
}

.se-clarify-csubmit:hover:not(:disabled) {
  opacity: 0.9;
}

.se-clarify-cskip:disabled,
.se-clarify-csubmit:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
</style>
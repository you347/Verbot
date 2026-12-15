<script setup lang="ts">
/**
 * 注册生日选择器（纯 Vue）：可选单日选择，自带日历弹层，不挂 React 岛。
 * 规则：可选；一旦选择，最晚只能选「今天 - 8 年 - 1 天」，
 * 因此任何可选日期都满足「早于今天且年龄大于 8 岁」。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { birthday_bounds, iso_date } from './birthday'

const props = withDefaults(defineProps<{ modelValue?: string }>(), { modelValue: '' })
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

interface DateParts {
  year: number
  month: number
  day: number
}

interface DayCell {
  key: string
  iso: string
  day: number
  outside: boolean
  disabled: boolean
  selected: boolean
  today: boolean
}

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日']
const bounds = birthday_bounds()

const root = ref<HTMLElement | null>(null)
const trigger = ref<HTMLButtonElement | null>(null)
const open = ref(false)
const view_year = ref(0)
const view_month = ref(0)

function parse_iso(value: string): DateParts | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (!match) return null
  const year = Number(match[1])
  const month = Number(match[2]) - 1
  const day = Number(match[3])
  const date = new Date(year, month, day)
  if (
    date.getFullYear() !== year ||
    date.getMonth() !== month ||
    date.getDate() !== day
  ) {
    return null
  }
  return { year, month, day }
}

const min_index = computed(() => {
  const p = parse_iso(bounds.min)!
  return p.year * 12 + p.month
})
const max_index = computed(() => {
  const p = parse_iso(bounds.max)!
  return p.year * 12 + p.month
})
const view_index = computed(() => view_year.value * 12 + view_month.value)
const can_prev = computed(() => view_index.value > min_index.value)
const can_next = computed(() => view_index.value < max_index.value)

function set_view(year: number, month: number): void {
  const index = Math.min(max_index.value, Math.max(min_index.value, year * 12 + month))
  view_year.value = Math.floor(index / 12)
  view_month.value = index % 12
}

function move(months: number): void {
  set_view(view_year.value, view_month.value + months)
}

function toggle(): void {
  if (open.value) {
    open.value = false
    return
  }
  // 未选过时从最晚可选月份（8 年前的昨天所在月）打开，避免落在全禁用的当月
  const anchor = parse_iso(props.modelValue) ?? parse_iso(bounds.max)!
  set_view(anchor.year, anchor.month)
  open.value = true
}

function close(): void {
  open.value = false
}

function on_escape(): void {
  if (!open.value) return
  close()
  trigger.value?.focus()
}

function select_day(cell: DayCell): void {
  if (cell.disabled) return
  emit('update:modelValue', cell.iso)
  close()
  trigger.value?.focus()
}

function clear_value(): void {
  emit('update:modelValue', '')
  close()
  trigger.value?.focus()
}

const days = computed<DayCell[]>(() => {
  const first = new Date(view_year.value, view_month.value, 1)
  // 周一为一周起点
  const offset = (first.getDay() + 6) % 7
  const start = new Date(view_year.value, view_month.value, 1 - offset)
  const today_iso = iso_date(new Date())
  const cells: DayCell[] = []
  for (let i = 0; i < 42; i += 1) {
    const date = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i)
    const iso = iso_date(date)
    cells.push({
      key: iso,
      iso,
      day: date.getDate(),
      outside:
        date.getMonth() !== view_month.value || date.getFullYear() !== view_year.value,
      disabled: iso < bounds.min || iso > bounds.max,
      selected: iso === props.modelValue,
      today: iso === today_iso
    })
  }
  return cells
})

function on_document_pointerdown(event: PointerEvent): void {
  if (!open.value || !root.value) return
  if (!root.value.contains(event.target as Node)) close()
}

onMounted(() => {
  document.addEventListener('pointerdown', on_document_pointerdown)
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', on_document_pointerdown)
})
</script>

<template>
  <div ref="root" class="birthday" data-birthday-picker @keydown.esc.stop="on_escape">
    <button
      ref="trigger"
      type="button"
      class="birthday__trigger"
      aria-haspopup="dialog"
      :aria-expanded="open"
      @click="toggle"
    >
      <span class="birthday__value" :class="{ 'is-placeholder': !props.modelValue }">
        {{ props.modelValue || '选择生日（可选）' }}
      </span>
      <svg
        class="birthday__icon"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.8"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <rect x="3.5" y="5" width="17" height="15" rx="2.6" />
        <path d="M3.5 9.5h17M8 3.5v3M16 3.5v3" />
      </svg>
    </button>

    <div v-if="open" class="birthday__panel" role="dialog" aria-label="选择生日">
      <div class="birthday__header">
        <button
          type="button"
          class="birthday__nav"
          aria-label="上一年"
          :disabled="!can_prev"
          @click="move(-12)"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m11 7-5 5 5 5M18 7l-5 5 5 5" />
          </svg>
        </button>
        <button
          type="button"
          class="birthday__nav"
          aria-label="上个月"
          :disabled="!can_prev"
          @click="move(-1)"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m15 7-5 5 5 5" />
          </svg>
        </button>
        <span class="birthday__view" aria-live="polite">{{ view_year }} 年 {{ view_month + 1 }} 月</span>
        <button
          type="button"
          class="birthday__nav"
          aria-label="下个月"
          :disabled="!can_next"
          @click="move(1)"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m9 7 5 5-5 5" />
          </svg>
        </button>
        <button
          type="button"
          class="birthday__nav"
          aria-label="下一年"
          :disabled="!can_next"
          @click="move(12)"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m13 7 5 5-5 5M6 7l5 5-5 5" />
          </svg>
        </button>
      </div>

      <div class="birthday__weekdays" aria-hidden="true">
        <span v-for="weekday in WEEKDAYS" :key="weekday">{{ weekday }}</span>
      </div>

      <div class="birthday__grid">
        <button
          v-for="cell in days"
          :key="cell.key"
          type="button"
          class="birthday__day"
          :class="{
            'is-outside': cell.outside,
            'is-selected': cell.selected,
            'is-today': cell.today
          }"
          :disabled="cell.disabled"
          :aria-label="cell.iso"
          :aria-pressed="cell.selected"
          @click="select_day(cell)"
        >
          {{ cell.day }}
        </button>
      </div>

      <div class="birthday__footer">
        <span class="birthday__hint">需早于今天且年龄大于 8 岁</span>
        <button
          v-if="props.modelValue"
          type="button"
          class="birthday__clear"
          @click="clear_value"
        >
          清除生日
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.birthday {
  position: relative;
  width: 100%;
}

.birthday__trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  height: 44px;
  padding: 0 12px;
  border: 1px solid var(--text-4);
  border-radius: var(--radius-lg);
  background: var(--surface);
  color: var(--text);
  font-family: inherit;
  font-size: var(--fs-base);
  text-align: left;
  transition:
    border-color var(--dur-fast) ease,
    box-shadow var(--dur-mid) ease;
}

.birthday__trigger:hover {
  border-color: var(--text-2);
}

.birthday__trigger:focus-visible {
  border-color: var(--vb-cyan-strong);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--vb-cyan) 22%, transparent);
}

.birthday__value {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.birthday__value.is-placeholder {
  color: var(--text-3);
}

.birthday__icon {
  flex: none;
  width: 16px;
  height: 16px;
  color: var(--text-3);
}

.birthday__panel {
  position: absolute;
  z-index: 30;
  top: calc(100% + 6px);
  left: 0;
  width: min(100%, 320px);
  padding: 12px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-lg);
  background: var(--surface-elevated);
  box-shadow: var(--shadow-lg);
}

.birthday__header {
  display: flex;
  align-items: center;
  gap: 2px;
  margin-bottom: 8px;
}

.birthday__view {
  flex: 1;
  text-align: center;
  font-size: var(--fs-sm);
  font-weight: var(--fw-semibold);
  color: var(--text);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.birthday__nav {
  display: grid;
  place-items: center;
  flex: none;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  transition:
    background var(--dur-fast) ease,
    color var(--dur-fast) ease;
}

.birthday__nav svg {
  width: 16px;
  height: 16px;
}

.birthday__nav:hover:not(:disabled) {
  background: var(--surface-2);
  color: var(--text);
}

.birthday__nav:disabled {
  color: var(--text-3);
  cursor: not-allowed;
}

.birthday__weekdays {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: 4px;
  margin-bottom: 4px;
}

.birthday__weekdays span {
  display: grid;
  place-items: center;
  height: 24px;
  font-size: var(--fs-xs);
  color: var(--text-3);
}

.birthday__grid {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: 4px;
}

.birthday__day {
  display: grid;
  place-items: center;
  height: 34px;
  border-radius: var(--radius-sm);
  color: var(--text);
  font-size: var(--fs-sm);
  font-variant-numeric: tabular-nums;
  transition:
    background var(--dur-fast) ease,
    color var(--dur-fast) ease;
}

.birthday__day:hover:not(:disabled) {
  background: var(--surface-2);
}

.birthday__day.is-outside {
  color: var(--text-3);
}

.birthday__day.is-today {
  box-shadow: inset 0 0 0 1px var(--vb-cyan-strong);
}

.birthday__day.is-selected,
.birthday__day.is-selected:hover:not(:disabled) {
  background: var(--accent);
  color: var(--accent-contrast);
  font-weight: var(--fw-semibold);
}

/* 不可选日期（超出 120 年～8 岁边界）仍保持 --text-3 的 ≥ 4.5:1，不用 opacity 压暗 */
.birthday__day:disabled {
  background: transparent;
  color: var(--text-3);
  cursor: not-allowed;
}

.birthday__day.is-selected:disabled {
  background: var(--accent);
  color: var(--accent-contrast);
}

.birthday__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--border);
}

.birthday__hint {
  font-size: var(--fs-xs);
  line-height: 16px;
  color: var(--text-3);
}

.birthday__clear {
  flex: none;
  min-height: 28px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  white-space: nowrap;
  transition:
    background var(--dur-fast) ease,
    color var(--dur-fast) ease;
}

.birthday__clear:hover {
  background: var(--surface-2);
  color: var(--text);
}
</style>

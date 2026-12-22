<script setup lang="ts">
/**
 * 本文件用途：P3 工作台空态展示组件（从 Dashboard 拆出的纯展示层）。
 *
 * 只负责展示：标题/副标题 + 输入区插槽 + 「最近的工作」或新用户快捷入口。
 * 不取数、不触达路由与 store；数据与动作全部由父级（Dashboard）传入/接住：
 *   - recent_rows：已格式化的真实最近会话行（排序/裁剪由父级完成）；
 *   - starter_pills：当前系统真能执行的示例指令；
 *   - #composer 插槽：保持 ComposerBar 的 v-model 绑定仍留在 Dashboard 中。
 */
export interface WorkbenchEmptyRecentRow {
  session_id: string
  title: string
  status_label: string
  status_color: string
  time_label: string
}

export interface WorkbenchEmptyStarterPill {
  key: string
  label: string
  prompt: string
  icon: string
}

const props = defineProps<{
  recent_rows: WorkbenchEmptyRecentRow[]
  starter_pills: readonly WorkbenchEmptyStarterPill[]
}>()

const emit = defineEmits<{
  'open-session': [session_id: string]
  'apply-pill': [prompt: string]
}>()

function on_open_session(session_id: string): void {
  emit('open-session', session_id)
}

function on_apply_pill(prompt: string): void {
  emit('apply-pill', prompt)
}
</script>

<template>
  <div class="empty" data-wb-empty>
    <div class="empty__hero">
      <h1 class="empty__title">有什么交给我？</h1>
      <p class="empty__sub">描述目标，Agent 会拆解步骤、调用工具，并把结果交付给你。</p>
    </div>

    <div class="empty__composer">
      <slot name="composer" />
    </div>

    <!-- 有历史会话：展示真实「最近的工作」，替代固定建议胶囊 -->
    <div v-if="props.recent_rows.length" class="recent">
      <div class="recent__head">
        <span class="recent__title">最近的工作</span>
      </div>
      <ul class="recent__list">
        <li v-for="row in props.recent_rows" :key="row.session_id">
          <button
            type="button"
            class="recent__item"
            :title="row.title || '未命名会话'"
            @click="on_open_session(row.session_id)"
          >
            <i
              class="recent__dot"
              :style="{ background: row.status_color }"
              aria-hidden="true"
            />
            <span class="recent__name">{{ row.title || '未命名会话' }}</span>
            <span class="recent__meta">
              {{ row.status_label }}
              <template v-if="row.status_label && row.time_label">·</template>
              {{ row.time_label }}
            </span>
          </button>
        </li>
      </ul>
    </div>

    <!-- 新用户：保留轻量快捷入口作为引导 -->
    <div v-else class="empty__pills">
      <span class="empty__pills-label">或者从这些开始</span>
      <button
        v-for="p in props.starter_pills"
        :key="p.key"
        type="button"
        class="pill"
        @click="on_apply_pill(p.prompt)"
      >
        <svg
          class="pill__icon"
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.7"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <template v-if="p.icon === 'folder'">
            <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
          </template>
          <template v-else-if="p.icon === 'search'">
            <circle cx="11" cy="11" r="6.5" />
            <path d="m16 16 5 5" />
          </template>
          <template v-else-if="p.icon === 'doc'">
            <path d="M7 3h7l4 4v14H7z" />
            <path d="M14 3v4h4M10 12h5M10 16h5" />
          </template>
          <template v-else>
            <path d="m8 8-4 4 4 4M16 8l4 4-4 4M13 5l-2 14" />
          </template>
        </svg>
        {{ p.label }}
      </button>
    </div>
  </div>
</template>

<style scoped>
/* ======================= 空态（v3 产品级收敛） ======================= */
.empty {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  overflow-y: auto;
  padding: clamp(32px, 6vh, 72px) 16px 48px;
}

.empty__hero {
  width: 100%;
  max-width: var(--content-w, 800px);
  display: flex;
  flex-direction: column;
  align-items: center;
  margin: 0 0 24px;
  animation: emptyRise 200ms var(--ease-out) both;
}

.empty__title {
  margin: 0;
  text-align: center;
  font-size: 28px;
  font-weight: 550;
  letter-spacing: -0.015em;
  line-height: 38px;
  text-wrap: balance;
  color: var(--text);
}

.empty__sub {
  margin: 8px 0 0;
  text-align: center;
  font-size: 14px;
  line-height: 22px;
  color: var(--text-2);
  text-wrap: balance;
}

.empty__composer {
  width: 100%;
  max-width: var(--content-w, 800px);
  animation: emptyRise 200ms var(--ease-out) 60ms both;
}

/* 新用户快捷入口：去胶囊化，改为轻量双列网格按钮 */
.empty__pills {
  width: 100%;
  max-width: var(--content-w, 800px);
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin-top: 20px;
  animation: emptyRise 200ms var(--ease-out) 110ms both;
}

.empty__pills-label {
  grid-column: 1 / -1;
  padding: 0 2px 2px;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
}

/* 空态分级入场：只动 transform / opacity，减弱动效走全局回退 */
@keyframes emptyRise {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

/* 单个快捷入口：中性色、小圆角、默认无背景 */
.pill {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 10px;
  height: 40px;
  padding: 0 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-2);
  cursor: pointer;
  transition:
    background 120ms var(--ease-out),
    border-color 120ms var(--ease-out),
    color 120ms var(--ease-out);
}

.pill:hover {
  background: var(--surface-hover);
  border-color: var(--border-strong);
  color: var(--text);
}

.pill__icon {
  flex: none;
  color: var(--text-3);
}

.pill:hover .pill__icon {
  color: var(--text-2);
}

/* ======================= 空态「最近的工作」 ======================= */
.recent {
  width: 100%;
  max-width: var(--content-w, 800px);
  margin-top: 28px;
  animation: emptyRise 200ms var(--ease-out) 110ms both;
}

.recent__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 0 2px 8px;
}

.recent__title {
  font-size: 12px;
  font-weight: var(--fw-medium);
  line-height: 18px;
  color: var(--text-3);
}

.recent__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.recent__item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  height: 40px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text);
  text-align: left;
  cursor: pointer;
  transition: background 120ms var(--ease-out);
}

.recent__item:hover {
  background: var(--surface-hover);
}

.recent__dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.recent__name {
  flex: 1;
  min-width: 0;
  font-size: 14px;
  line-height: 20px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.recent__meta {
  flex: none;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
  font-variant-numeric: tabular-nums;
}
</style>

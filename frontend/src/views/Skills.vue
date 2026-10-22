<script setup lang="ts">
/**
 * 本文件用途：技能中心（内置 Skill 目录 + 参数说明 + 「用这个技能建任务」）。
 * 依据契约：scaffold_spec.md 第 9 节 Skills + contracts/openapi/java-api.yaml 第六节 skill（只读）
 *
 * 布局决定（2026-10-20 第二期 F）：
 *   原来是「左侧列表 + 右侧 el-descriptions/el-table」，参数表占了大半屏却没有层级。
 *   改成「能力卡网格 + 右侧详情抽屉」：卡上先给足扫读信息（编码/名称/说明/阶段/状态），
 *   点开才看参数，并且能一键把这个技能带进任务。
 *
 * 真实性约束：Skill 目录只读，不提供任何写操作；阶段禁用如实标注。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getSkill, type SkillDetail, type SkillListItem } from '@/api/agent'
import { useAgentStore } from '@/stores/agent'
import { useUiStore } from '@/stores/ui'

const router = useRouter()
const agent_store = useAgentStore()
const ui = useUiStore()

const selected = ref<SkillDetail | null>(null)
const detail_loading = ref(false)
const drawer_open = ref(false)

/** 阶段筛选（'' = 全部） */
const phase_filter = ref('')

const skills = computed(() => agent_store.skills)

/** 阶段集合（从真实数据派生，不写死 P0/P1） */
const phases = computed(() => {
  const set = new Set(skills.value.map((s) => s.phase).filter(Boolean))
  return [...set].sort()
})

const filtered = computed(() =>
  phase_filter.value ? skills.value.filter((s) => s.phase === phase_filter.value) : skills.value
)

const active_count = computed(() => skills.value.filter((s) => s.is_active).length)

onMounted(async () => {
  await agent_store.fetchSkills().catch(() => undefined)
})

async function open_detail(skill: SkillListItem): Promise<void> {
  drawer_open.value = true
  detail_loading.value = true
  try {
    selected.value = await getSkill(skill.id)
  } catch {
    // 详情失败时仍展示列表项信息，不把抽屉关掉
    selected.value = { ...skill, parameters: {} }
  } finally {
    detail_loading.value = false
  }
}

function close_drawer(): void {
  drawer_open.value = false
  selected.value = null
}

/** 参数定义渲染为「参数名 / 类型」数组 */
const parameter_entries = computed<[string, string][]>(() =>
  Object.entries(selected.value?.parameters ?? {})
)

/** 用这个技能建任务：把技能写进输入条预填，再跳到工作台 */
function use_in_task(): void {
  const skill = selected.value
  if (!skill) return
  ui.composer_prefill = `用 ${skill.skill_code} 技能，`
  ui.openNewTask()
  drawer_open.value = false
  void router.push('/dashboard')
}

/** 阶段语义：P0/P1 已开放，其余标注未开放（不改后端，只做展示提示） */
function phase_tone(phase: string): string {
  return phase === 'P0' || phase === 'P1' ? 'is-open' : 'is-later'
}
</script>

<template>
  <div class="verbot-page skills">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">技能</h2>
        <p class="verbot-page__subtitle">
          共 {{ skills.length }} 个 · 启用 {{ active_count }} 个 · 内置目录只读
        </p>
      </div>
      <div class="verbot-page__actions">
        <div class="skills__phases">
          <button
            type="button"
            class="skills__phase"
            :class="{ on: phase_filter === '' }"
            @click="phase_filter = ''"
          >
            全部 <span class="mono">{{ skills.length }}</span>
          </button>
          <button
            v-for="p in phases"
            :key="p"
            type="button"
            class="skills__phase"
            :class="{ on: phase_filter === p }"
            @click="phase_filter = p"
          >
            {{ p }}
            <span class="mono">{{ skills.filter((s) => s.phase === p).length }}</span>
          </button>
        </div>
      </div>
    </div>

    <!-- 能力卡网格 -->
    <div v-if="filtered.length" class="skills__grid">
      <button
        v-for="skill in filtered"
        :key="skill.id"
        type="button"
        class="scard"
        :class="{ 'is-open': drawer_open && selected?.id === skill.id }"
        @click="open_detail(skill)"
      >
        <div class="scard__top">
          <span class="scard__code mono">{{ skill.skill_code }}</span>
          <span class="scard__state" :class="{ on: skill.is_active }">
            {{ skill.is_active ? '启用' : '未启用' }}
          </span>
        </div>
        <div class="scard__name">{{ skill.name }}</div>
        <p class="scard__desc">{{ skill.description || '—' }}</p>
        <div class="scard__foot">
          <span class="scard__phase mono" :class="phase_tone(skill.phase)">{{ skill.phase }}</span>
          <span class="scard__hint mono">查看参数 →</span>
        </div>
      </button>
    </div>
    <div v-else class="skills__empty">
      <span class="skills__empty-mark" aria-hidden="true">◇</span>
      <p>暂无 Skill 数据</p>
      <span class="mono">请确认后端 :8080 与登录状态</span>
    </div>

    <!-- 详情抽屉 -->
    <Teleport to="body">
      <Transition name="drawer">
        <aside v-if="drawer_open && selected" class="sdrawer">
          <header class="sdrawer__bar">
            <span class="sdrawer__label mono">技能详情</span>
            <button type="button" class="sdrawer__close" aria-label="关闭" @click="close_drawer">
              ×
            </button>
          </header>

          <div v-loading="detail_loading" class="sdrawer__scroll">
            <div class="sdrawer__head">
              <span class="sdrawer__code mono">{{ selected.skill_code }}</span>
              <h3 class="sdrawer__name">{{ selected.name }}</h3>
              <p class="sdrawer__desc">{{ selected.description || '—' }}</p>
            </div>

            <div class="sdrawer__fields">
              <div><span>阶段</span><b class="mono">{{ selected.phase }}</b></div>
              <div><span>状态</span><b class="mono">{{ selected.is_active ? '启用' : '未启用' }}</b></div>
              <div><span>参数</span><b class="mono">{{ parameter_entries.length }}</b></div>
            </div>

            <div class="sdrawer__section">
              <div class="sdrawer__section-head">
                <span>参数定义</span>
                <span class="mono">{{ parameter_entries.length }} 项</span>
              </div>
              <div v-if="parameter_entries.length">
                <div v-for="[name, type] in parameter_entries" :key="name" class="params__row">
                  <span class="params__name mono">{{ name }}</span>
                  <span class="params__type mono">{{ type }}</span>
                </div>
              </div>
              <div v-else class="params__empty mono">该技能无参数</div>
            </div>

            <p class="sdrawer__note">
              P0/P1 阶段禁用 shell_exec / code_exec（调用返回「P2 阶段开放」）。
            </p>
          </div>

          <footer class="sdrawer__foot">
            <button type="button" class="btn btn-primary sdrawer__use" @click="use_in_task">
              用这个技能建任务
            </button>
          </footer>
        </aside>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
/* 阶段筛选 chips */
.skills__phases {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
}
.skills__phase {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-1) var(--sp-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-xs);
  color: var(--text-3);
  transition:
    border-color var(--dur-mid) var(--ease-out),
    color var(--dur-mid) var(--ease-out),
    background var(--dur-mid) var(--ease-out);
}
.skills__phase span {
  font-size: var(--fs-nano);
  color: var(--text-4);
}
.skills__phase:hover {
  border-color: var(--border-strong);
  color: var(--text);
}
.skills__phase.on {
  border-color: var(--border-accent);
  background: var(--accent-tint);
  color: var(--accent-text);
}
.skills__phase.on span {
  color: var(--accent);
}

/* 能力卡网格 */
.skills__grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(268px, 1fr));
  gap: var(--sp-3);
  align-content: start;
}

.scard {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  padding: var(--sp-3);
  text-align: left;
  background: var(--surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-card);
  transition:
    background var(--dur-mid) var(--ease-out),
    box-shadow var(--dur-mid) var(--ease-out),
    /* 卡片是"确认打开"的落点：欠阻尼微回弹，和拖拽的过阻尼相反 */
    transform 160ms var(--ease-spring);
}
.scard:hover {
  background: var(--surface-hover);
  box-shadow: var(--shadow-card-hover);
  transform: translateY(-2px);
}
.scard:active {
  transform: translateY(1px);
}
.scard.is-open {
  background: var(--accent-tint);
  box-shadow:
    var(--shadow-card-hover),
    0 0 0 1px var(--border-accent);
}

.scard__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
}
.scard__code {
  font-size: var(--fs-micro);
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--accent-text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.scard__state {
  flex: none;
  padding: 0 var(--sp-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-family: var(--font-cond);
  /* 「启用 / 未启用」是中文状态词，不是记号 —— 从 nano 提到最小可读档 */
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.04em;
  color: var(--text-4);
}
.scard__state.on {
  border-color: color-mix(in srgb, var(--st-running) 46%, transparent);
  color: var(--st-running);
}

.scard__name {
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text);
}
.scard__desc {
  margin: 0;
  font-size: var(--fs-xs);
  line-height: var(--lh-base);
  color: var(--text-3);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  min-height: 40px;
}
.scard__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 2px;
  padding-top: var(--sp-2);
  border-top: 1px solid var(--border);
}
.scard__phase {
  padding: 0 var(--sp-1);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  letter-spacing: 0.08em;
  color: var(--text-3);
}
.scard__phase.is-open {
  border-color: color-mix(in srgb, var(--st-done) 44%, transparent);
  color: var(--st-done);
}
.scard__phase.is-later {
  border-style: dashed;
  color: var(--text-4);
}
.scard__hint {
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-4);
  opacity: 0;
  transition: opacity var(--dur-mid) var(--ease-out);
}
.scard:hover .scard__hint {
  opacity: 1;
}

/* 空态 */
.skills__empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-16) var(--sp-4);
}
.skills__empty-mark {
  font-size: var(--fs-xl);
  color: var(--text-4);
}
.skills__empty p {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text-2);
}
.skills__empty span:last-child {
  font-size: var(--fs-xs);
  color: var(--text-3);
}

/* 详情抽屉 */
.sdrawer {
  position: fixed;
  top: 54px;
  right: 0;
  bottom: 26px;
  z-index: 700;
  width: 400px;
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border-left: 1px solid var(--border-strong);
  box-shadow: var(--shadow-lg);
}
.sdrawer__bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--border-strong);
}
.sdrawer__label {
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-3);
}
.sdrawer__close {
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  border-radius: var(--radius-sm);
  color: var(--text-3);
  font-size: var(--fs-md);
  line-height: 1;
}
.sdrawer__close:hover {
  background: var(--surface-2);
  color: var(--text);
}

.sdrawer__scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--sp-4);
}

.sdrawer__head {
  padding-bottom: var(--sp-3);
  border-bottom: 1px solid var(--border);
}
.sdrawer__code {
  font-size: var(--fs-micro);
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--accent-text);
}
.sdrawer__name {
  margin: var(--sp-1) 0 0;
  font-family: var(--font-latin);
  font-size: var(--fs-lg);
  font-weight: var(--fw-semibold);
  color: var(--text);
}
.sdrawer__desc {
  margin: var(--sp-2) 0 0;
  font-size: var(--fs-sm);
  line-height: var(--lh-base);
  color: var(--text-2);
}

/* 字段栏：1px 网格 */
.sdrawer__fields {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1px;
  background: var(--border);
  margin: var(--sp-3) 0;
  border: 1px solid var(--border);
}
.sdrawer__fields div {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  padding: var(--sp-2);
  background: var(--surface);
}
.sdrawer__fields span {
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--text-3);
}
.sdrawer__fields b {
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  color: var(--text);
}

.sdrawer__section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: var(--sp-2);
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-3);
}
.sdrawer__section-head span:last-child {
  font-family: var(--font-mono);
  letter-spacing: 0;
  color: var(--text-4);
}

.params__row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--sp-3);
  padding: var(--sp-2) 0;
  border-top: 1px solid var(--border);
}
.params__name {
  font-size: var(--fs-xs);
  color: var(--text);
}
.params__type {
  font-size: var(--fs-micro);
  color: var(--accent-text);
}
.params__empty {
  padding: var(--sp-3) 0;
  border-top: 1px solid var(--border);
  font-size: var(--fs-xs);
  color: var(--text-4);
}

.sdrawer__note {
  margin: var(--sp-4) 0 0;
  padding: var(--sp-2) var(--sp-3);
  border-left: 2px solid var(--st-waiting);
  background: var(--st-waiting-tint);
  font-size: var(--fs-xs);
  line-height: var(--lh-base);
  color: var(--text-2);
}

.sdrawer__foot {
  flex: none;
  padding: var(--sp-3) var(--sp-4);
  border-top: 1px solid var(--border);
  background: var(--surface-2);
}
.sdrawer__use {
  width: 100%;
  padding: var(--sp-2) var(--sp-3);
  font-size: var(--fs-sm);
}

/* 抽屉滑入（与任务抽屉同一套过渡） */
.drawer-enter-active,
.drawer-leave-active {
  transition:
    transform 220ms var(--ease-out),
    opacity 220ms var(--ease-out);
}
.drawer-enter-from,
.drawer-leave-to {
  transform: translateX(26px);
  opacity: 0;
}
</style>

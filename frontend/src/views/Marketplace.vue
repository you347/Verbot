<script setup lang="ts">
/**
 * 本文件用途：插件市场（2026-12-12）—— 插件 / 技能 / MCP 统一入口。
 * 依据：需求「把插件技能 MCP 提取到一个市场，放到左侧搜索下面；技能支持添加、删除」。
 * 说明：
 *   - 插件 = 内置原子工具（只读目录，卡片上可「使用」把工具写进新任务输入条）；
 *   - 技能 = 工作流技能（支持上传 SKILL.md/.skill/.zip 与删除）；
 *   - MCP = 复用设置页的服务器管理面板（嵌入渲染，凭据仍只回掩码）。
 * 不造数据：全部来自 /api/v1/tools、/api/v1/skills、/api/v1/mcp/servers。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { ElMessage } from '@/ui/message'
import { useAgentStore } from '@/stores/agent'
import { useUiStore } from '@/stores/ui'
import { deleteSkill, uploadSkill } from '@/api/agent'
import type { SkillListItem, ToolListItem } from '@/api/agent'
import AppIcon from '@/components/shell/AppIcon.vue'
import EmptyState from '@/components/EmptyState.vue'
import McpSettings from '@/views/settings/McpSettings.vue'
import type { IconName } from '@/components/shell/icons'

type MarketTab = 'plugins' | 'skills' | 'mcp'

const route = useRoute()
const router = useRouter()
const agent_store = useAgentStore()
const ui = useUiStore()

const tabs: { key: MarketTab; label: string }[] = [
  { key: 'plugins', label: '插件' },
  { key: 'skills', label: '技能' },
  { key: 'mcp', label: 'MCP' }
]

/** 标签从 URL ?tab= 恢复，刷新/分享保持当前页 */
function resolve_tab(): MarketTab {
  const raw = String(route.query.tab ?? '')
  return raw === 'skills' || raw === 'mcp' ? raw : 'plugins'
}

const tab = ref<MarketTab>(resolve_tab())
const keyword = ref('')
const risk_filter = ref('')
const phase_filter = ref('')
const manage_mode = ref(false)
const loading = ref(false)

watch(
  () => route.query.tab,
  () => {
    tab.value = resolve_tab()
  }
)

watch(tab, () => {
  keyword.value = ''
  risk_filter.value = ''
  phase_filter.value = ''
})

function switch_tab(next: MarketTab): void {
  tab.value = next
  void router.replace({ query: { ...route.query, tab: next } })
}

const tools = computed(() => agent_store.tools)
const skills = computed(() => agent_store.skills)

const risks = computed(() => [...new Set(tools.value.map((t) => t.risk_level).filter(Boolean))])
const phases = computed(() => [...new Set(skills.value.map((s) => s.phase).filter(Boolean))].sort())

const filtered_tools = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return tools.value.filter((tool) => {
    if (risk_filter.value && tool.risk_level !== risk_filter.value) return false
    if (!kw) return true
    return [tool.tool_code, tool.name, tool.description].some((value) =>
      String(value ?? '').toLowerCase().includes(kw)
    )
  })
})

const filtered_skills = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return skills.value.filter((skill) => {
    if (phase_filter.value && skill.phase !== phase_filter.value) return false
    if (!kw) return true
    return [skill.skill_code, skill.name, skill.description, skill.trigger_text].some((value) =>
      String(value ?? '').toLowerCase().includes(kw)
    )
  })
})

/** 工具卡片图标：按工具语义取最近的内置图标，未知回退 grid */
const TOOL_ICONS: Record<string, IconName> = {
  file_search: 'search',
  file_read: 'doc',
  file_write: 'pencil',
  file_edit: 'pencil',
  apply_patch: 'code',
  grep: 'search',
  code_search: 'code',
  office_docx_write: 'doc',
  office_xlsx_write: 'grid',
  office_read: 'doc',
  web_search: 'search',
  web_scrape: 'external',
  browser: 'external',
  shell_exec: 'code',
  code_exec: 'code',
  todo: 'list',
  ask_user: 'help'
}

function tool_icon(code: string): IconName {
  return TOOL_ICONS[code] ?? 'grid'
}

function use_tool(tool: ToolListItem): void {
  ui.composer_prefill = `请使用工具「${tool.name}」（${tool.tool_code}）完成任务：`
  ui.openNewTask()
  void router.push('/dashboard')
}

function use_skill(skill: SkillListItem): void {
  ui.composer_prefill = `请使用「${skill.name}」工作流技能：`
  ui.openNewTask()
  void router.push('/dashboard')
}

async function remove_skill(skill: SkillListItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除技能「${skill.name}」会同时解除所有 Agent 的绑定，确定删除？`,
      '删除技能',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    await deleteSkill(skill.id)
    ElMessage.success('技能已删除')
    await agent_store.fetchSkills()
  } catch {
    // request.ts 已统一提示
  }
}

/* ------------------------------- 上传技能 ------------------------------- */

const upload_open = ref(false)
const upload_file = ref<File | null>(null)
const uploading = ref(false)
const file_input = ref<HTMLInputElement | null>(null)

function pick_file(): void {
  file_input.value?.click()
}

function on_file_change(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (file) upload_file.value = file
  input.value = ''
}

function on_drop(event: DragEvent): void {
  const file = event.dataTransfer?.files?.[0]
  if (file) upload_file.value = file
}

function open_upload(): void {
  upload_file.value = null
  upload_open.value = true
}

async function submit_upload(): Promise<void> {
  if (!upload_file.value) {
    ElMessage.warning('请先选择 SKILL.md / .skill / .zip 文件')
    return
  }
  uploading.value = true
  try {
    const created = await uploadSkill(upload_file.value)
    ElMessage.success(`技能「${created.name}」已上架`)
    upload_open.value = false
    upload_file.value = null
    await agent_store.fetchSkills()
  } catch {
    // request.ts 已统一提示
  } finally {
    uploading.value = false
  }
}

onMounted(async () => {
  loading.value = true
  await Promise.all([
    agent_store.fetchTools().catch(() => undefined),
    agent_store.fetchSkills().catch(() => undefined)
  ])
  loading.value = false
})
</script>

<template>
  <div class="verbot-page market">
    <header class="market__head">
      <div>
        <h1>插件市场</h1>
        <p>发现并安装插件、技能和 MCP，拓展 Verbot 的能力。</p>
      </div>
      <button
        v-if="tab !== 'mcp'"
        class="btn btn-ghost pg-btn"
        type="button"
        @click="manage_mode = !manage_mode"
      >
        <AppIcon name="sliders" :size="15" />
        <span>{{ manage_mode ? '完成' : '管理' }}</span>
      </button>
    </header>

    <div class="market__bar">
      <div class="market__tabs" role="tablist" aria-label="插件市场分类">
        <button
          v-for="item in tabs"
          :key="item.key"
          type="button"
          role="tab"
          class="market__tab"
          :class="{ 'is-active': tab === item.key }"
          :aria-selected="tab === item.key"
          @click="switch_tab(item.key)"
        >
          {{ item.label }}
        </button>
      </div>

      <div v-if="tab !== 'mcp'" class="market__tools">
        <el-input
          v-model="keyword"
          class="market__search"
          :placeholder="tab === 'plugins' ? '搜索插件' : '搜索技能'"
          clearable
        />
        <button
          v-if="tab === 'skills'"
          class="btn btn-primary btn-sm"
          type="button"
          @click="open_upload"
        >
          + 上传技能
        </button>
      </div>
    </div>

    <div v-if="tab === 'plugins'" class="market__chips">
      <button
        type="button"
        class="mchip"
        :class="{ 'is-on': !risk_filter }"
        @click="risk_filter = ''"
      >
        全部
      </button>
      <button
        v-for="risk in risks"
        :key="risk"
        type="button"
        class="mchip"
        :class="{ 'is-on': risk_filter === risk }"
        @click="risk_filter = risk_filter === risk ? '' : risk"
      >
        {{ risk === 'low' ? '低风险' : risk === 'high' ? '高风险' : '中风险' }}
      </button>
      <span class="market__count num">{{ filtered_tools.length }} 个内置工具</span>
    </div>

    <div v-else-if="tab === 'skills'" class="market__chips">
      <button
        type="button"
        class="mchip"
        :class="{ 'is-on': !phase_filter }"
        @click="phase_filter = ''"
      >
        全部
      </button>
      <button
        v-for="phase in phases"
        :key="phase"
        type="button"
        class="mchip"
        :class="{ 'is-on': phase_filter === phase }"
        @click="phase_filter = phase_filter === phase ? '' : phase"
      >
        {{ phase }}
      </button>
      <span class="market__count num">{{ filtered_skills.length }} 个技能</span>
    </div>

    <!-- 插件（内置工具） -->
    <template v-if="tab === 'plugins'">
      <div v-if="loading" class="market__loading">加载中…</div>
      <EmptyState
        v-else-if="!filtered_tools.length"
        mark="○"
        title="没有匹配的插件"
        desc="换个关键词或风险等级再试"
        action-label="清除筛选"
        :on-action="() => { keyword = ''; risk_filter = '' }"
      />
      <div v-else class="market__grid">
        <article v-for="tool in filtered_tools" :key="tool.id" class="mcard">
          <span class="mcard__icon"><AppIcon :name="tool_icon(tool.tool_code)" :size="20" /></span>
          <div class="mcard__main">
            <div class="mcard__title">
              <b>{{ tool.name }}</b>
              <span class="mcard__chip">{{ tool.risk_level || 'medium' }}</span>
              <span v-if="!tool.is_active" class="mcard__chip">未启用</span>
            </div>
            <p class="mcard__desc">{{ tool.description || '内置原子工具' }}</p>
            <p class="mcard__meta mono">{{ tool.tool_code }} · {{ tool.phase }}</p>
          </div>
          <button class="btn btn-ghost btn-sm mcard__act" type="button" @click="use_tool(tool)">
            使用
          </button>
        </article>
      </div>
    </template>

    <!-- 技能（工作流技能；支持上传/删除） -->
    <template v-else-if="tab === 'skills'">
      <div v-if="loading" class="market__loading">加载中…</div>
      <EmptyState
        v-else-if="!filtered_skills.length"
        mark="○"
        title="没有匹配的技能"
        desc="请尝试其他搜索词，或上传一个 SKILL.md / .skill / .zip"
        action-label="上传技能"
        :on-action="open_upload"
      />
      <div v-else class="market__grid">
        <article v-for="skill in filtered_skills" :key="skill.id" class="mcard">
          <span class="mcard__icon"><AppIcon name="sparkle" :size="20" /></span>
          <div class="mcard__main">
            <div class="mcard__title">
              <b>{{ skill.name }}</b>
              <span class="mcard__chip">{{ skill.phase }}</span>
              <span v-if="!skill.is_active" class="mcard__chip">未启用</span>
            </div>
            <p class="mcard__desc">{{ skill.description || skill.trigger_text || '用户上传的技能' }}</p>
            <p class="mcard__meta mono">{{ skill.skill_code }}</p>
          </div>
          <div class="mcard__actions">
            <button class="btn btn-ghost btn-sm" type="button" @click="use_skill(skill)">
              使用
            </button>
            <button
              v-if="manage_mode"
              class="btn btn-ghost btn-sm mcard__danger"
              type="button"
              @click="remove_skill(skill)"
            >
              删除
            </button>
          </div>
        </article>
      </div>
    </template>

    <!-- MCP（复用设置页的服务器管理面板） -->
    <McpSettings v-else embedded />

    <!-- 上传技能（对齐参考图：拖放区 + 格式提示） -->
    <el-dialog v-model="upload_open" title="上传技能" width="520px" destroy-on-close>
      <div
        class="upload"
        role="button"
        tabindex="0"
        @click="pick_file"
        @keydown.enter="pick_file"
        @dragover.prevent
        @drop.prevent="on_drop"
      >
        <input
          ref="file_input"
          type="file"
          accept=".md,.markdown,.skill,.zip"
          hidden
          @change="on_file_change"
        />
        <AppIcon name="archive" :size="22" />
        <p>{{ upload_file ? upload_file.name : '拖放或点击上传' }}</p>
        <span v-if="upload_file" class="upload__size">
          {{ (upload_file.size / 1024).toFixed(1) }} KB
        </span>
      </div>
      <ul class="upload__hints">
        <li>包含根级 SKILL.md 文件的 zip 或 .skill 文件</li>
        <li>SKILL.md 包含以 YAML 格式编写的技能名称和描述</li>
      </ul>
      <template #footer>
        <button class="btn btn-ghost btn-sm" type="button" @click="upload_open = false">
          取消
        </button>
        <button
          class="btn btn-primary btn-sm"
          type="button"
          :disabled="uploading"
          @click="submit_upload"
        >
          {{ uploading ? '上传中…' : '确认' }}
        </button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.market {
  padding: 24px 28px 40px;
  max-width: 1120px;
}
.market__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}
.market__head h1 {
  margin: 0 0 6px;
  font-size: 20px;
}
.market__head p {
  margin: 0;
  color: var(--text-3, #9b9b9b);
  font-size: 13px;
}
.market__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.08));
  padding-bottom: 8px;
}
.market__tabs {
  display: flex;
  gap: 18px;
}
.market__tab {
  position: relative;
  padding: 6px 2px;
  border: 0;
  background: transparent;
  color: var(--text-3, #9b9b9b);
  font-size: 13px;
  cursor: pointer;
}
.market__tab:hover {
  color: var(--text, #ececec);
}
.market__tab.is-active {
  color: var(--text, #ececec);
  font-weight: 600;
}
.market__tab.is-active::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: -9px;
  height: 2px;
  border-radius: 2px;
  background: var(--accent, #ececec);
}
.market__tools {
  display: flex;
  align-items: center;
  gap: 8px;
}
.market__search {
  width: 280px;
}
.market__chips {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin: 14px 0 4px;
}
.mchip {
  padding: 3px 10px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: var(--surface-2, rgba(255, 255, 255, 0.06));
  color: var(--text-2, #b4b4b4);
  font-size: 12px;
  cursor: pointer;
}
.mchip:hover {
  color: var(--text, #ececec);
}
.mchip.is-on {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.16));
  background: var(--surface-1, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.market__count {
  margin-left: auto;
  color: var(--text-3, #9b9b9b);
  font-size: 12px;
}
.market__loading {
  padding: 40px 0;
  text-align: center;
  color: var(--text-3, #9b9b9b);
  font-size: 13px;
}
.market__grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 10px;
  margin-top: 12px;
}
.mcard {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 14px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.08));
  border-radius: 12px;
  background: var(--surface-1, rgba(255, 255, 255, 0.02));
}
.mcard__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 38px;
  height: 38px;
  border-radius: 10px;
  background: var(--surface-2, rgba(255, 255, 255, 0.08));
  color: var(--text-2, #b4b4b4);
}
.mcard__main {
  min-width: 0;
  flex: 1;
}
.mcard__title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 14px;
}
.mcard__chip {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--surface-2, rgba(255, 255, 255, 0.08));
  color: var(--text-3, #9b9b9b);
  font-size: 11px;
}
.mcard__desc {
  margin: 5px 0 0;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  color: var(--text-2, #b4b4b4);
  font-size: 12px;
  line-height: 1.55;
}
.mcard__meta {
  margin: 6px 0 0;
  color: var(--text-3, #9b9b9b);
  font-size: 11px;
}
.mcard__actions {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: none;
}
.mcard__act {
  flex: none;
}
.mcard__danger {
  color: #f07178;
}
.upload {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 150px;
  border: 1px dashed var(--border-strong, rgba(255, 255, 255, 0.18));
  border-radius: 10px;
  background: var(--surface-2, rgba(255, 255, 255, 0.04));
  color: var(--text-2, #b4b4b4);
  font-size: 13px;
  cursor: pointer;
}
.upload:hover {
  border-color: var(--accent, #ececec);
}
.upload p {
  margin: 0;
  max-width: 90%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.upload__size {
  color: var(--text-3, #9b9b9b);
  font-size: 11px;
}
.upload__hints {
  margin: 14px 0 0;
  padding-left: 18px;
  color: var(--text-3, #9b9b9b);
  font-size: 12px;
  line-height: 1.8;
}
</style>

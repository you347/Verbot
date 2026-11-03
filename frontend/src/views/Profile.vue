<script setup lang="ts">
/**
 * 个人中心（设置型：左侧分组锚点 200px + 右侧单列 max 720）。
 * 分组：账号 / 偏好 / 播报 / 安全 —— 只重排信息架构与外观，接口调用与业务行为保持不变。
 */
import { onMounted, reactive, ref } from 'vue'
import {
  createApiKey,
  deleteApiKey,
  getSettings,
  listApiKeys,
  updateApiKey,
  type ApiKey,
  type ApiKeyCreateRequest,
  type UserSettings
} from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { listTasks } from '@/api/task'
import { listOutputs } from '@/api/resource'
import { listReports } from '@/api/report'
import { getUsageSummary, type UsageSummary } from '@/api/usage'
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'
import SettingsLayout from '@/components/pages/SettingsLayout.vue'

const auth = useAuthStore()

const GROUPS = [
  { id: 'account', label: '账号' },
  { id: 'prefs', label: '偏好' },
  { id: 'tts', label: '播报' },
  { id: 'security', label: '安全' }
]

/* ------------------------------- 基本资料 ------------------------------- */
const profile_form = reactive({ username: '', avatar_url: '' })

/* ------------------------------- 绑定邮箱 ------------------------------- */
const email_dialog = ref(false)
const email_form = reactive({ email: '', email_code: '' })
const email_countdown = ref(0)

/* ------------------------------- 修改密码 ------------------------------- */
const password_dialog = ref(false)
const password_form = reactive({ old_password: '', new_password: '' })

/* ------------------------------- API Key -------------------------------- */
const api_keys = ref<ApiKey[]>([])
const keys_loading = ref(false)
const key_dialog = ref(false)
const key_form = reactive<ApiKeyCreateRequest>({
  provider: 'bailian',
  alias: '',
  api_key: '',
  model_name: '',
  base_url: ''
})
/** 弹窗状态：create = 新增；edit = 编辑（只改别名 / 默认模型名 / Base URL） */
const key_mode = ref<'create' | 'edit'>('create')
const editing_key_id = ref<number | null>(null)
const key_saving = ref(false)

/* ------------------------------- 账号概览 ------------------------------- */
const stats = reactive({ tasks: 0, outputs: 0, reports: 0 })

/* ------------------------------- 用量 ------------------------------- */
const usage = ref<UsageSummary | null>(null)
const usage_loading = ref(false)

/* ------------------------------- 用户设置 ------------------------------- */
const settings = ref<UserSettings | null>(null)
const settings_saving = ref(false)
const settings_form = reactive({
  tts_enabled: true,
  tts_volume: 60,
  tts_error: true,
  tts_waiting_input: true,
  tts_done: true,
  tts_status_change: false,
  theme: 'light',
  workspace_paths: '',
  default_token_budget: ''
})

const budget_saving = ref(false)

onMounted(async () => {
  profile_form.username = auth.profile?.username ?? ''
  await Promise.all([
    auth.fetchProfile().catch(() => undefined),
    load_api_keys(),
    load_settings(),
    load_stats(),
    load_usage()
  ])
  profile_form.username = auth.user_profile?.username ?? profile_form.username
  profile_form.avatar_url = auth.user_profile?.avatar_url ?? ''
})

/* ------------------------------- 资料动作 ------------------------------- */
async function handle_save_profile(): Promise<void> {
  await auth
    .updateProfile({ username: profile_form.username, avatar_url: profile_form.avatar_url })
    .catch(() => undefined)
  ElMessage.success('资料已保存')
}

async function handle_send_email_code(): Promise<void> {
  if (!email_form.email) {
    ElMessage.warning('请先填写邮箱')
    return
  }
  try {
    await auth.sendCode({ target: email_form.email, type: 'bind_email' })
    ElMessage.success('验证码已发送')
    email_countdown.value = 60
    const timer = setInterval(() => {
      email_countdown.value -= 1
      if (email_countdown.value <= 0) clearInterval(timer)
    }, 1000)
  } catch {
    // 统一错误提示
  }
}

async function handle_bind_email(): Promise<void> {
  await auth
    .bindEmail({ email: email_form.email, email_code: email_form.email_code })
    .catch(() => undefined)
  ElMessage.success('邮箱已绑定')
  email_dialog.value = false
  email_form.email = ''
  email_form.email_code = ''
}

async function handle_change_password(): Promise<void> {
  await auth.changePassword({ ...password_form }).catch(() => undefined)
  ElMessage.success('密码已修改')
  password_dialog.value = false
  password_form.old_password = ''
  password_form.new_password = ''
}

async function handle_delete_account(): Promise<void> {
  try {
    await ElMessageBox.confirm('注销后账号与数据将保留 30 天后物理清除，确定继续？', '注销确认', {
      type: 'warning'
    })
  } catch {
    return
  }
  await auth.deleteAccount().catch(() => undefined)
}

/* ------------------------------- API Key -------------------------------- */
async function load_api_keys(): Promise<void> {
  keys_loading.value = true
  try {
    api_keys.value = await listApiKeys()
  } catch {
    api_keys.value = []
  } finally {
    keys_loading.value = false
  }
}

function reset_key_form(): void {
  key_form.provider = 'bailian'
  key_form.alias = ''
  key_form.api_key = ''
  key_form.model_name = ''
  key_form.base_url = ''
}

function open_key_dialog(): void {
  key_mode.value = 'create'
  editing_key_id.value = null
  reset_key_form()
  key_dialog.value = true
}

/** 编辑态：预填可改字段；Provider 与明文 Key 不展示，也不提交 */
function open_edit_key_dialog(row: ApiKey): void {
  key_mode.value = 'edit'
  editing_key_id.value = row.id
  reset_key_form()
  key_form.provider = row.provider || 'bailian'
  key_form.alias = row.alias ?? ''
  key_form.model_name = row.model_name ?? ''
  key_form.base_url = row.base_url ?? ''
  key_dialog.value = true
}

/** 校验并归一化可编辑字段（trim；别名/模型名 ≤50，Base URL ≤200） */
function normalize_key_fields(): { alias: string; model_name: string; base_url: string } | null {
  const alias = key_form.alias.trim()
  const model_name = key_form.model_name.trim()
  const base_url = (key_form.base_url ?? '').trim()
  if (!alias || !model_name) {
    ElMessage.warning('别名与模型名为必填项')
    return null
  }
  if (alias.length > 50 || model_name.length > 50) {
    ElMessage.warning('别名与模型名不能超过 50 个字符')
    return null
  }
  if (base_url.length > 200) {
    ElMessage.warning('Base URL 不能超过 200 个字符')
    return null
  }
  return { alias, model_name, base_url }
}

async function handle_save_key(): Promise<void> {
  const fields = normalize_key_fields()
  if (!fields) return

  const api_key = key_form.api_key.trim()
  if (key_mode.value === 'create' && !api_key) {
    ElMessage.warning('请填写 API Key')
    return
  }
  if (key_mode.value === 'edit' && editing_key_id.value == null) return

  key_saving.value = true
  try {
    if (key_mode.value === 'edit') {
      await updateApiKey(editing_key_id.value as number, {
        alias: fields.alias,
        model_name: fields.model_name,
        base_url: fields.base_url
      })
      ElMessage.success('已保存')
    } else {
      await createApiKey({
        provider: key_form.provider,
        alias: fields.alias,
        api_key,
        model_name: fields.model_name,
        base_url: fields.base_url
      })
      ElMessage.success('已添加')
    }
    key_dialog.value = false
    await load_api_keys()
  } catch {
    // request.ts 已弹出可读错误；弹窗保留，用户修正后可直接重试
  } finally {
    key_saving.value = false
  }
}

async function handle_toggle_key(row: ApiKey): Promise<void> {
  await updateApiKey(row.id, { is_active: !row.is_active }).catch(() => undefined)
  await load_api_keys()
}

async function handle_delete_key(id: number): Promise<void> {
  try {
    await ElMessageBox.confirm('删除后绑定的 Agent 将无法调用该 Key，确定删除？', '删除确认', {
      type: 'warning'
    })
  } catch {
    return
  }
  await deleteApiKey(id).catch(() => undefined)
  await load_api_keys()
}

/* ------------------------------- 用户设置 ------------------------------- */
/** 账号概览：三个 total 用 size=1 拿，不拉整页数据 */
async function load_stats(): Promise<void> {
  const [tasks, outputs, reports] = await Promise.all([
    listTasks({ page: 1, size: 1 }).catch(() => null),
    listOutputs({ page: 1, size: 1 }).catch(() => null),
    listReports({ page: 1, size: 1 }).catch(() => null)
  ])
  stats.tasks = tasks?.total ?? 0
  stats.outputs = outputs?.total ?? 0
  stats.reports = reports?.total ?? 0
}

async function load_usage(): Promise<void> {
  usage_loading.value = true
  try {
    usage.value = await getUsageSummary(30)
  } catch {
    // 统一错误提示
  } finally {
    usage_loading.value = false
  }
}

async function load_settings(): Promise<void> {
  try {
    settings.value = await getSettings()
    settings_form.tts_enabled = settings.value.tts_enabled
    settings_form.tts_volume = settings.value.tts_volume
    settings_form.tts_error = settings.value.tts_scenes?.error ?? true
    settings_form.tts_waiting_input = settings.value.tts_scenes?.waiting_input ?? true
    settings_form.tts_done = settings.value.tts_scenes?.done ?? true
    settings_form.tts_status_change = settings.value.tts_scenes?.status_change ?? false
    settings_form.theme = settings.value.theme ?? 'light'
    settings_form.workspace_paths = (settings.value.workspace_paths ?? []).join('\n')
    settings_form.default_token_budget =
      settings.value.default_token_budget == null ? '' : String(settings.value.default_token_budget)
  } catch {
    // 统一错误提示
  }
}

/** 保存默认预算：留空 = 不限制；传 0 后端会清除限制 */
async function handle_save_budget(): Promise<void> {
  const raw = String(settings_form.default_token_budget ?? '').trim()
  if (raw && !/^\d+$/.test(raw)) {
    ElMessage.warning('预算只能是整数 token 数')
    return
  }
  budget_saving.value = true
  try {
    await auth.updateSettings({ default_token_budget: raw ? Number(raw) : 0 })
    ElMessage.success(raw ? `默认预算已设为 ${Number(raw).toLocaleString('zh-CN')} token` : '已取消预算限制')
    await load_settings()
  } catch {
    // 统一错误提示
  } finally {
    budget_saving.value = false
  }
}

/** token 读数：看板上要能一眼比大小 */
function fmt_tokens(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}k`
  return n.toLocaleString('zh-CN')
}

const usage_total_tokens = () =>
  (usage.value?.total.input_tokens ?? 0) + (usage.value?.total.output_tokens ?? 0)

function agent_share(input: number, output: number): string {
  const total = usage_total_tokens()
  if (total <= 0) return '0%'
  return `${Math.round(((input + output) / total) * 100)}%`
}

async function handle_save_settings(): Promise<void> {
  settings_saving.value = true
  try {
    await auth.updateSettings({
      tts_enabled: settings_form.tts_enabled,
      tts_volume: settings_form.tts_volume,
      tts_scenes: {
        error: settings_form.tts_error,
        waiting_input: settings_form.tts_waiting_input,
        done: settings_form.tts_done,
        status_change: settings_form.tts_status_change
      },
      theme: settings_form.theme,
      workspace_paths: settings_form.workspace_paths
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
    })
    ElMessage.success('设置已保存')
  } catch {
    // 统一错误提示
  } finally {
    settings_saving.value = false
  }
}
</script>

<template>
  <SettingsLayout title="个人中心" desc="账号、偏好、播报与安全" :groups="GROUPS">
    <!-- ==================== 账号 ==================== -->
    <section id="account" class="sp-sec">
      <h2 class="sp-sec__title">账号</h2>

      <div class="pf-stats">
        <div class="pf-stat">
          <span class="pf-stat__label">任务</span>
          <strong class="pf-stat__value">{{ stats.tasks }}</strong>
        </div>
        <div class="pf-stat">
          <span class="pf-stat__label">产出</span>
          <strong class="pf-stat__value">{{ stats.outputs }}</strong>
        </div>
        <div class="pf-stat">
          <span class="pf-stat__label">简报</span>
          <strong class="pf-stat__value">{{ stats.reports }}</strong>
        </div>
        <div class="pf-stat">
          <span class="pf-stat__label">近 30 天 token</span>
          <strong class="pf-stat__value">{{ fmt_tokens(usage_total_tokens()) }}</strong>
        </div>
      </div>

      <div class="pf-fields">
        <div class="pf-field">
          <span class="pf-field__label">昵称</span>
          <el-input v-model="profile_form.username" placeholder="账号昵称" />
        </div>
        <div class="pf-field">
          <span class="pf-field__label">头像</span>
          <el-input v-model="profile_form.avatar_url" placeholder="头像 URL" />
        </div>
        <div class="pf-field">
          <span class="pf-field__label">手机</span>
          <span class="pf-field__value">{{ auth.user_profile?.phone ?? '—' }}</span>
        </div>
        <div class="pf-field">
          <span class="pf-field__label">邮箱</span>
          <span class="pf-field__value pf-field__value--row">
            {{ auth.user_profile?.email ?? '未绑定' }}
            <button v-ripple type="button" class="pf-link" @click="email_dialog = true">
              绑定/更换
            </button>
          </span>
        </div>
      </div>

      <div class="pf-acts">
        <button v-ripple type="button" class="pf-btn pf-btn--primary" @click="handle_save_profile">
          保存资料
        </button>
      </div>

      <div class="pf-sub">
        <h3 class="pf-sub__title">我的用量</h3>
        <span class="pf-sub__hint">近 30 天</span>
      </div>

      <Skeleton v-if="usage_loading" type="list" :rows="2" />
      <EmptyState
        v-else-if="!usage || usage.total.llm_calls === 0"
        mark="▦"
        title="还没有用量记录"
        desc="跑一个任务后，这里会出现 token 消耗与 Agent 分布"
      />
      <template v-else>
        <div class="pf-usage">
          <div class="pf-usage__cell">
            <span class="pf-usage__label">输入</span>
            <strong class="pf-usage__value">{{ fmt_tokens(usage.total.input_tokens) }}</strong>
          </div>
          <div class="pf-usage__cell">
            <span class="pf-usage__label">输出</span>
            <strong class="pf-usage__value">{{ fmt_tokens(usage.total.output_tokens) }}</strong>
          </div>
          <div class="pf-usage__cell">
            <span class="pf-usage__label">调用</span>
            <strong class="pf-usage__value">{{ usage.total.llm_calls }}</strong>
          </div>
          <div class="pf-usage__cell" :class="{ 'is-warn': usage.total.estimated_rows > 0 }">
            <span class="pf-usage__label">估算行</span>
            <strong class="pf-usage__value">{{ usage.total.estimated_rows }}</strong>
          </div>
        </div>

        <div class="pf-agent">
          <div
            v-for="row in usage.by_agent.slice(0, 3)"
            :key="row.agent_id ?? row.agent_name"
            class="pf-agent__row"
          >
            <span class="pf-agent__name">{{ row.agent_name }}</span>
            <span class="pf-agent__bar">
              <span
                class="pf-agent__fill"
                :style="{ width: agent_share(row.input_tokens, row.output_tokens) }"
              />
            </span>
            <span class="pf-agent__num">{{ fmt_tokens(row.input_tokens + row.output_tokens) }}</span>
          </div>
        </div>

        <div class="pf-acts">
          <button v-ripple type="button" class="pf-btn" @click="$router.push('/usage')">
            查看完整用量
          </button>
        </div>
      </template>
    </section>

    <!-- ==================== 偏好 ==================== -->
    <section id="prefs" class="sp-sec">
      <h2 class="sp-sec__title">偏好</h2>

      <div class="pf-field">
        <span class="pf-field__label">界面主题</span>
        <div class="pf-radios">
          <button
            type="button"
            class="pf-radio"
            :class="{ 'is-on': settings_form.theme === 'light' }"
            @click="settings_form.theme = 'light'"
          >
            浅色
          </button>
          <button
            type="button"
            class="pf-radio"
            :class="{ 'is-on': settings_form.theme === 'dark' }"
            @click="settings_form.theme = 'dark'"
          >
            深色
          </button>
        </div>
      </div>

      <div class="pf-field pf-field--stack">
        <span class="pf-field__label">工作区路径</span>
        <el-input
          v-model="settings_form.workspace_paths"
          type="textarea"
          :rows="3"
          placeholder="C:\Users\demo\workspace&#10;D:\projects"
        />
      </div>
      <p class="pf-note">每行一个路径。任务执行时只允许在这些目录内读写。</p>

      <div class="pf-field">
        <span class="pf-field__label">默认 token 预算</span>
        <el-input
          v-model="settings_form.default_token_budget"
          placeholder="留空 = 不限制；例如 50000"
        />
      </div>
      <p class="pf-note">
        新建任务时套用。累计用量达 80% 会在任务里提示，达 100% 立即停止并置为「等待输入」——
        停在哪一步、花了多少，都能在任务详情和简报里看到。
      </p>

      <div class="pf-acts">
        <button
          v-ripple
          type="button"
          class="pf-btn pf-btn--primary"
          :disabled="settings_saving"
          @click="handle_save_settings"
        >
          {{ settings_saving ? '保存中…' : '保存设置' }}
        </button>
        <button
          v-ripple
          type="button"
          class="pf-btn"
          :disabled="budget_saving"
          @click="handle_save_budget"
        >
          {{ budget_saving ? '保存中…' : '保存预算' }}
        </button>
      </div>
    </section>

    <!-- ==================== 播报 ==================== -->
    <section id="tts" class="sp-sec">
      <h2 class="sp-sec__title">播报</h2>

      <div class="pf-row">
        <div class="pf-row__text">
          <span class="pf-row__title">语音播报</span>
          <span class="pf-row__desc">Agent 在特定场景下通过 TTS 语音提醒</span>
        </div>
        <button
          type="button"
          class="pf-sw"
          :class="{ 'is-on': settings_form.tts_enabled }"
          :aria-checked="settings_form.tts_enabled"
          role="switch"
          @click="settings_form.tts_enabled = !settings_form.tts_enabled"
        >
          <i />
        </button>
      </div>

      <div class="pf-row" :class="{ 'is-disabled': !settings_form.tts_enabled }">
        <div class="pf-row__text">
          <span class="pf-row__title">播报音量</span>
          <span class="pf-row__desc">0–100</span>
        </div>
        <div class="pf-vol">
          <input
            v-model.number="settings_form.tts_volume"
            type="range"
            min="0"
            max="100"
            class="pf-vol__track"
            :disabled="!settings_form.tts_enabled"
          />
          <span class="pf-vol__val">{{ settings_form.tts_volume }}</span>
        </div>
      </div>

      <div class="pf-field pf-field--stack" :class="{ 'is-disabled': !settings_form.tts_enabled }">
        <span class="pf-field__label">播报场景</span>
        <div class="pf-checks">
          <label class="pf-check" :class="{ 'is-on': settings_form.tts_error }">
            <input
              v-model="settings_form.tts_error"
              type="checkbox"
              :disabled="!settings_form.tts_enabled"
            />
            <span>出错</span>
          </label>
          <label class="pf-check" :class="{ 'is-on': settings_form.tts_waiting_input }">
            <input
              v-model="settings_form.tts_waiting_input"
              type="checkbox"
              :disabled="!settings_form.tts_enabled"
            />
            <span>等待输入</span>
          </label>
          <label class="pf-check" :class="{ 'is-on': settings_form.tts_done }">
            <input
              v-model="settings_form.tts_done"
              type="checkbox"
              :disabled="!settings_form.tts_enabled"
            />
            <span>完成</span>
          </label>
          <label class="pf-check" :class="{ 'is-on': settings_form.tts_status_change }">
            <input
              v-model="settings_form.tts_status_change"
              type="checkbox"
              :disabled="!settings_form.tts_enabled"
            />
            <span>状态变化</span>
          </label>
        </div>
      </div>

      <div class="pf-acts">
        <button
          v-ripple
          type="button"
          class="pf-btn pf-btn--primary"
          :disabled="settings_saving"
          @click="handle_save_settings"
        >
          {{ settings_saving ? '保存中…' : '保存设置' }}
        </button>
      </div>
    </section>

    <!-- ==================== 安全 ==================== -->
    <section id="security" class="sp-sec">
      <h2 class="sp-sec__title">安全</h2>

      <div class="pf-sub">
        <h3 class="pf-sub__title">API Key 管理</h3>
        <button v-ripple type="button" class="pf-btn pf-btn--small" @click="open_key_dialog">
          添加
        </button>
      </div>

      <Skeleton v-if="keys_loading && !api_keys.length" type="cards" :rows="2" />
      <EmptyState
        v-else-if="!api_keys.length"
        mark="▤"
        title="还没有 API Key"
        desc="点击右上角「添加」，Agent 将据此调用大模型"
      />
      <div v-else class="pf-keys">
        <article
          v-for="row in api_keys"
          :key="row.id"
          class="pf-key"
          :class="{ 'is-off': !row.is_active }"
        >
          <div class="pf-key__bar">
            <span class="pf-key__no">№ {{ row.id }}</span>
            <span class="pf-key__state" :class="row.is_active ? 'is-on' : 'is-off'">
              {{ row.is_active ? '启用' : '停用' }}
            </span>
          </div>
          <div class="pf-key__body">
            <div class="pf-key__name">{{ row.alias }}</div>
            <div class="pf-key__meta">
              <span class="pf-key__tag">{{ row.provider }}</span>
              <span class="pf-key__tag">{{ row.model_name }}</span>
              <span class="pf-key__mask">{{ row.key_mask }}</span>
            </div>
          </div>
          <div class="pf-key__acts">
            <button
              v-ripple
              type="button"
              class="pf-btn pf-btn--small"
              @click="open_edit_key_dialog(row as ApiKey)"
            >
              编辑
            </button>
            <button
              v-ripple
              type="button"
              class="pf-btn pf-btn--small"
              @click="handle_toggle_key(row as ApiKey)"
            >
              {{ row.is_active ? '停用' : '启用' }}
            </button>
            <button
              v-ripple
              type="button"
              class="pf-btn pf-btn--small pf-btn--danger"
              @click="handle_delete_key(row.id)"
            >
              删除
            </button>
          </div>
        </article>
      </div>

      <div class="pf-row">
        <div class="pf-row__text">
          <span class="pf-row__title">修改密码</span>
          <span class="pf-row__desc">修改后其他设备的登录会话将失效</span>
        </div>
        <button v-ripple type="button" class="pf-btn" @click="password_dialog = true">
          修改密码
        </button>
      </div>

      <div class="pf-row">
        <div class="pf-row__text">
          <span class="pf-row__title">注销账号</span>
          <span class="pf-row__desc">账号与数据保留 30 天后物理清除</span>
        </div>
        <button v-ripple type="button" class="pf-btn pf-btn--danger" @click="handle_delete_account">
          注销账号
        </button>
      </div>
    </section>

    <!-- ========== 弹窗（功能不变，外观统一） ========== -->
    <el-dialog v-model="email_dialog" title="绑定邮箱" width="440px">
      <el-form label-position="top">
        <el-form-item label="邮箱">
          <el-input v-model="email_form.email" />
        </el-form-item>
        <el-form-item label="邮箱验证码">
          <div class="pf-code-row">
            <el-input v-model="email_form.email_code" maxlength="6" />
            <el-button :disabled="email_countdown > 0" @click="handle_send_email_code">
              {{ email_countdown > 0 ? `${email_countdown}s` : '获取验证码' }}
            </el-button>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="email_dialog = false">取消</el-button>
        <el-button type="primary" @click="handle_bind_email">确定绑定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="password_dialog" title="修改密码" width="440px">
      <el-form label-position="top">
        <el-form-item label="旧密码">
          <el-input v-model="password_form.old_password" type="password" show-password />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="password_form.new_password" type="password" show-password />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="password_dialog = false">取消</el-button>
        <el-button type="primary" @click="handle_change_password">确定修改</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="key_dialog"
      :title="key_mode === 'edit' ? '编辑 API Key' : '添加 API Key'"
      width="480px"
    >
      <el-form label-position="top">
        <el-form-item v-if="key_mode === 'create'" label="提供商">
          <el-radio-group v-model="key_form.provider">
            <el-radio-button value="bailian">百炼</el-radio-button>
            <el-radio-button value="qwen">qwen</el-radio-button>
            <el-radio-button value="deepseek">deepseek</el-radio-button>
            <el-radio-button value="claude">claude</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="别名">
          <el-input v-model="key_form.alias" maxlength="50" show-word-limit />
        </el-form-item>
        <el-form-item v-if="key_mode === 'create'" label="API Key（明文仅本次提交使用）">
          <el-input v-model="key_form.api_key" type="password" show-password />
        </el-form-item>
        <el-form-item label="默认模型名">
          <el-input v-model="key_form.model_name" maxlength="50" show-word-limit placeholder="如 qwen3.8-flash" />
        </el-form-item>
        <el-form-item label="自定义 Base URL（可选）">
          <el-input v-model="key_form.base_url" maxlength="200" show-word-limit />
        </el-form-item>
      </el-form>
      <p class="pf-note">
        这里填的是该 API Key 的默认模型名；已单独配置 model_name 的 Agent 不受影响。
      </p>
      <template #footer>
        <el-button @click="key_dialog = false">取消</el-button>
        <el-button type="primary" :loading="key_saving" @click="handle_save_key">
          {{ key_mode === 'edit' ? '保存' : '添加' }}
        </el-button>
      </template>
    </el-dialog>
  </SettingsLayout>
</template>

<style scoped>
/* ============ 分组 ============ */
.sp-sec {
  display: flex;
  flex-direction: column;
  gap: 12px;
  scroll-margin-top: 16px;
}
.sp-sec__title {
  margin: 0;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--text-3, #9b9b9b);
}
.pf-sub {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 8px;
}
.pf-sub__title {
  margin: 0;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-2, #5d5d5d);
}
.pf-sub__hint {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* ============ 概览读数 ============ */
.pf-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}
.pf-stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface, #262626);
  min-width: 0;
}
.pf-stat__label {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.pf-stat__value {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 20px;
  font-weight: 600;
  line-height: 1.2;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}

/* ============ 字段栏 ============ */
.pf-fields {
  display: flex;
  flex-direction: column;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.pf-field {
  display: grid;
  grid-template-columns: 104px minmax(0, 1fr);
  align-items: center;
  gap: 12px;
  min-height: 48px;
  padding: 6px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  min-width: 0;
}
.pf-field--stack {
  align-items: start;
  padding-top: 10px;
}
.pf-field__label {
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
  line-height: 36px;
}
.pf-field--stack .pf-field__label {
  line-height: 1.4;
  padding-top: 9px;
}
.pf-field__value {
  min-width: 0;
  font-size: 13px;
  color: var(--text, #ececec);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.pf-field__value--row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.pf-field.is-disabled {
  opacity: 0.5;
  pointer-events: none;
}
.pf-fields + .pf-field {
  border-top: none;
}
.sp-sec :deep(.el-input__wrapper) {
  min-height: 36px;
  border-radius: var(--radius-md, 8px);
}
.sp-sec :deep(.el-input__inner) {
  font-size: 13px;
}
.sp-sec :deep(.el-textarea__inner) {
  min-height: 84px;
  padding: 8px 12px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
  line-height: 1.6;
}

/* ============ 按钮 ============ */
.pf-acts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.pf-btn {
  height: 36px;
  padding: 0 16px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.18));
  border-radius: var(--radius-md, 8px);
  background: transparent;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-2, #5d5d5d);
  transition:
    background var(--dur-fast, 110ms) var(--ease-out, ease),
    border-color var(--dur-fast, 110ms) var(--ease-out, ease),
    color var(--dur-fast, 110ms) var(--ease-out, ease);
}
.pf-btn:hover:not(:disabled) {
  background: var(--surface-hover, #2f2f2f);
  color: var(--text, #ececec);
  border-color: var(--text-3, #9b9b9b);
}
.pf-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.pf-btn--primary {
  background: var(--accent, #ececec);
  border-color: transparent;
  color: var(--accent-contrast, #0d0d0d);
  font-weight: 600;
}
.pf-btn--primary:hover:not(:disabled) {
  background: var(--accent, #ececec);
  color: var(--accent-contrast, #0d0d0d);
  opacity: 0.86;
}
.pf-btn--danger {
  color: var(--st-error, #e5534b);
  border-color: var(--st-error, #e5534b);
}
.pf-btn--danger:hover:not(:disabled) {
  background: var(--st-error-tint, rgba(229, 83, 75, 0.12));
  color: var(--st-error, #e5534b);
  border-color: var(--st-error, #e5534b);
}
.pf-btn--small {
  height: 28px;
  padding: 0 10px;
  font-size: 12px;
}
.pf-link {
  padding: 0;
  border: none;
  background: none;
  font-size: 13px;
  color: var(--accent-text, #ececec);
  text-decoration: underline;
  text-underline-offset: 2px;
}

/* ============ 用量 ============ */
.pf-usage {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}
.pf-usage__cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  min-width: 0;
}
.pf-usage__label {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.pf-usage__value {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 16px;
  font-weight: 600;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}
.pf-usage__cell.is-warn .pf-usage__value {
  color: var(--st-waiting, #d0a215);
}
.pf-agent {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pf-agent__row {
  display: grid;
  grid-template-columns: minmax(96px, 180px) minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  font-size: 13px;
}
.pf-agent__name {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: var(--text-2, #5d5d5d);
}
.pf-agent__bar {
  height: 4px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #333333);
  overflow: hidden;
}
.pf-agent__fill {
  display: block;
  height: 100%;
  border-radius: var(--radius-pill, 999px);
  background: var(--accent, #ececec);
}
.pf-agent__num {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.pf-note {
  margin: -4px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3, #9b9b9b);
}

/* ============ 主题单选 ============ */
.pf-radios {
  display: flex;
  gap: 8px;
}
.pf-radio {
  height: 36px;
  padding: 0 16px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: transparent;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
  transition:
    background var(--dur-fast, 110ms) var(--ease-out, ease),
    border-color var(--dur-fast, 110ms) var(--ease-out, ease),
    color var(--dur-fast, 110ms) var(--ease-out, ease);
}
.pf-radio:hover {
  color: var(--text, #ececec);
  border-color: var(--text-3, #9b9b9b);
}
.pf-radio.is-on {
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
  border-color: var(--accent, #ececec);
  color: var(--text, #ececec);
  font-weight: 600;
}

/* ============ 开关 ============ */
.pf-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 48px;
  padding: 6px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.pf-row.is-disabled {
  opacity: 0.5;
  pointer-events: none;
}
.pf-row__text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.pf-row__title {
  font-size: 13px;
  font-weight: 500;
  color: var(--text, #ececec);
}
.pf-row__desc {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.pf-sw {
  flex: none;
  position: relative;
  width: 40px;
  height: 22px;
  padding: 0;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.18));
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #333333);
  transition:
    background var(--dur-fast, 110ms) var(--ease-out, ease),
    border-color var(--dur-fast, 110ms) var(--ease-out, ease);
}
.pf-sw.is-on {
  background: var(--accent, #ececec);
  border-color: transparent;
}
.pf-sw i {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: var(--radius-pill, 999px);
  background: var(--text, #ececec);
  transition: transform var(--dur-fast, 110ms) var(--ease-out, ease);
}
.pf-sw.is-on i {
  transform: translateX(18px);
  background: var(--accent-contrast, #0d0d0d);
}

/* ============ 音量 ============ */
.pf-vol {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: none;
}
.pf-vol__track {
  width: 160px;
  height: 4px;
  appearance: none;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #333333);
  outline: none;
}
.pf-vol__track::-webkit-slider-thumb {
  appearance: none;
  width: 14px;
  height: 14px;
  border-radius: var(--radius-pill, 999px);
  background: var(--accent, #ececec);
  cursor: pointer;
}
.pf-vol__val {
  width: 28px;
  text-align: right;
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text-2, #5d5d5d);
  font-variant-numeric: tabular-nums;
}

/* ============ 场景复选 ============ */
.pf-checks {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.pf-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
  transition:
    background var(--dur-fast, 110ms) var(--ease-out, ease),
    border-color var(--dur-fast, 110ms) var(--ease-out, ease),
    color var(--dur-fast, 110ms) var(--ease-out, ease);
}
.pf-check.is-on {
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
  border-color: var(--accent, #ececec);
  color: var(--text, #ececec);
}
.pf-check input {
  appearance: none;
  width: 14px;
  height: 14px;
  margin: 0;
  flex: none;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.18));
  border-radius: 4px;
  background: transparent;
}
.pf-check input:checked {
  background: var(--accent, #ececec);
  border-color: var(--accent, #ececec);
}

/* ============ API Key 卡 ============ */
.pf-keys {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(212px, 1fr));
  gap: 8px;
}
.pf-key {
  display: flex;
  flex-direction: column;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
  background: var(--surface, #262626);
  overflow: hidden;
  transition: border-color var(--dur-fast, 110ms) var(--ease-out, ease);
}
.pf-key:hover {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.18));
}
.pf-key.is-off {
  opacity: 0.62;
}
.pf-key__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 10px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.pf-key__no {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.pf-key__state {
  font-size: 12px;
  font-weight: 600;
}
.pf-key__state.is-on {
  color: var(--st-done, #3fa66a);
}
.pf-key__state.is-off {
  color: var(--text-3, #9b9b9b);
}
.pf-key__body {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 10px;
  min-width: 0;
}
.pf-key__name {
  font-size: 14px;
  font-weight: 600;
  color: var(--text, #ececec);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.pf-key__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  min-width: 0;
}
.pf-key__tag {
  padding: 0 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.pf-key__mask {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.pf-key__acts {
  display: flex;
  gap: 6px;
  padding: 8px 10px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

/* ============ 弹窗内行 ============ */
.pf-code-row {
  display: flex;
  gap: 8px;
  width: 100%;
}

@media (max-width: 720px) {
  .pf-stats,
  .pf-usage {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .pf-field {
    grid-template-columns: minmax(0, 1fr);
    gap: 4px;
    align-items: stretch;
  }
  .pf-field__label {
    line-height: 1.4;
  }
  .pf-field--stack .pf-field__label {
    padding-top: 0;
  }
}

@media (prefers-reduced-motion: reduce) {
  .pf-btn,
  .pf-radio,
  .pf-sw,
  .pf-key,
  .pf-check {
    transition: none;
  }
}
</style>
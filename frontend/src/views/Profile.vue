<script setup lang="ts">
/**
 * 个人中心：资料、邮箱绑定、API Key 管理、播报与界面设置。
 * 改绘后：
 *   - 资料区 → 头像 + 字段栏（1px 网格标题栏风格）
 *   - API Key → 卡片网格（不是表格）
 *   - 设置区 → 自定义开关 / 音量条 / 键帽式单选
 *   - 弹窗保持功能，外观统一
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

const auth = useAuthStore()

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
const key_dialog = ref(false)
const key_form = reactive<ApiKeyCreateRequest>({
  provider: 'bailian',
  alias: '',
  api_key: '',
  model_name: '',
  base_url: ''
})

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
  workspace_paths: ''
})

onMounted(async () => {
  profile_form.username = auth.profile?.username ?? ''
  await Promise.all([
    auth.fetchProfile().catch(() => undefined),
    load_api_keys(),
    load_settings()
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
  try {
    api_keys.value = await listApiKeys()
  } catch {
    api_keys.value = []
  }
}

function open_key_dialog(): void {
  key_form.provider = 'bailian'
  key_form.alias = ''
  key_form.api_key = ''
  key_form.model_name = ''
  key_form.base_url = ''
  key_dialog.value = true
}

async function handle_create_key(): Promise<void> {
  if (!key_form.alias || !key_form.api_key || !key_form.model_name) {
    ElMessage.warning('别名、API Key、模型名为必填项')
    return
  }
  await createApiKey({ ...key_form }).catch(() => undefined)
  ElMessage.success('已添加')
  key_dialog.value = false
  await load_api_keys()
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
  } catch {
    // 统一错误提示
  }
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
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">个人中心</h2>
        <p class="verbot-page__subtitle">资料、邮箱绑定、API Key 与播报/界面设置</p>
      </div>
    </div>

    <!-- ========== 资料卡 ========== -->
    <section class="verbot-card">
      <div class="phead">
        <h3 class="phead__label">基本资料</h3>
        <div class="phead__sep" />
        <span class="mono">{{ auth.user_profile?.username ?? '—' }}</span>
      </div>
      <div class="pfields">
        <div class="pfield pfield--wide">
          <span>昵称</span>
          <el-input v-model="profile_form.username" placeholder="账号昵称" size="small" />
        </div>
        <div class="pfield pfield--wide">
          <span>头像</span>
          <el-input v-model="profile_form.avatar_url" placeholder="头像 URL" size="small" />
        </div>
        <div class="pfield">
          <span>手机</span>
          <b class="mono">{{ auth.user_profile?.phone ?? '—' }}</b>
        </div>
        <div class="pfield">
          <span>邮箱</span>
          <div class="pfield__row">
            <b class="mono">{{ auth.user_profile?.email ?? '未绑定' }}</b>
            <button type="button" class="plink" @click="email_dialog = true">绑定/更换</button>
          </div>
        </div>
      </div>
      <div class="pacts">
        <button v-ripple type="button" class="pbtn pbtn--primary" @click="handle_save_profile">保存资料</button>
        <button v-ripple type="button" class="pbtn" @click="password_dialog = true">修改密码</button>
        <button v-ripple type="button" class="pbtn pbtn--danger" @click="handle_delete_account">注销账号</button>
      </div>
    </section>

    <!-- ========== API Key 管理（卡片网格） ========== -->
    <section class="verbot-card">
      <div class="phead">
        <h3 class="phead__label">API Key 管理</h3>
        <button v-ripple type="button" class="pbtn pbtn--primary pbtn--small" @click="open_key_dialog">添加</button>
      </div>
      <div v-if="!api_keys.length" class="pempty">
        <span class="pempty__mark" aria-hidden="true">▤</span>
        <p class="pempty__title">还没有 API Key</p>
        <p class="pempty__desc">点击上方按钮添加 Key，Agent 将据此调用大模型</p>
      </div>
      <div class="key-grid">
        <article
          v-for="row in api_keys"
          :key="row.id"
          class="keycard"
          :class="{ 'keycard--off': !row.is_active }"
        >
          <div class="keycard__bar">
            <span class="keycard__no mono">№ {{ row.id }}</span>
            <span class="keycard__status" :class="row.is_active ? 'is-running' : 'is-idle'">
              {{ row.is_active ? '启用' : '停用' }}
            </span>
          </div>
          <div class="keycard__body">
            <div class="keycard__name">{{ row.alias }}</div>
            <div class="keycard__meta">
              <span class="keycard__tag mono">{{ row.provider }}</span>
              <span class="keycard__tag mono">{{ row.model_name }}</span>
              <span class="keycard__mask mono">{{ row.key_mask }}</span>
            </div>
          </div>
          <div class="keycard__acts">
            <button
              v-ripple
              type="button"
              class="pbtn pbtn--small"
              @click="handle_toggle_key(row as ApiKey)"
            >
              {{ row.is_active ? '停用' : '启用' }}
            </button>
            <button
              v-ripple
              type="button"
              class="pbtn pbtn--small pbtn--danger"
              @click="handle_delete_key(row.id)"
            >
              删除
            </button>
          </div>
        </article>
      </div>
    </section>

    <!-- ========== 播报与界面设置 ========== -->
    <section class="verbot-card">
      <div class="phead">
        <h3 class="phead__label">播报与界面</h3>
        <div class="phead__sep" />
        <span class="mono">{{ settings_form.theme === 'dark' ? '深色' : '浅色' }}</span>
      </div>
      <div class="sgrid">
        <!-- 语音总开关 -->
        <div class="srow">
          <div class="srow__label">
            <span class="srow__title">语音播报</span>
            <span class="srow__desc">Agent 在特定场景下通过 TTS 语音提醒</span>
          </div>
          <button
            type="button"
            class="sw"
            :class="{ on: settings_form.tts_enabled }"
            @click="settings_form.tts_enabled = !settings_form.tts_enabled"
          >
            <i />
          </button>
        </div>

        <!-- 音量（仅播报开启时可用） -->
        <div class="srow" :class="{ disabled: !settings_form.tts_enabled }">
          <div class="srow__label">
            <span class="srow__title">播报音量</span>
            <span class="srow__desc">0–100</span>
          </div>
          <div class="vol">
            <input
              v-model.number="settings_form.tts_volume"
              type="range"
              min="0"
              max="100"
              class="vol__track"
              :disabled="!settings_form.tts_enabled"
            />
            <span class="vol__val mono">{{ settings_form.tts_volume }}</span>
          </div>
        </div>

        <!-- 场景复选 -->
        <div class="srow" :class="{ disabled: !settings_form.tts_enabled }">
          <div class="srow__label">
            <span class="srow__title">播报场景</span>
          </div>
          <div class="schecks">
            <label class="scheck" :class="{ on: settings_form.tts_error }">
              <input v-model="settings_form.tts_error" type="checkbox" :disabled="!settings_form.tts_enabled" />
              <span>出错</span>
            </label>
            <label class="scheck" :class="{ on: settings_form.tts_waiting_input }">
              <input v-model="settings_form.tts_waiting_input" type="checkbox" :disabled="!settings_form.tts_enabled" />
              <span>等待输入</span>
            </label>
            <label class="scheck" :class="{ on: settings_form.tts_done }">
              <input v-model="settings_form.tts_done" type="checkbox" :disabled="!settings_form.tts_enabled" />
              <span>完成</span>
            </label>
            <label class="scheck" :class="{ on: settings_form.tts_status_change }">
              <input v-model="settings_form.tts_status_change" type="checkbox" :disabled="!settings_form.tts_enabled" />
              <span>状态变化</span>
            </label>
          </div>
        </div>

        <!-- 主题单选 -->
        <div class="srow">
          <div class="srow__label">
            <span class="srow__title">界面主题</span>
          </div>
          <div class="sradios">
            <button
              type="button"
              class="sradio"
              :class="{ on: settings_form.theme === 'light' }"
              @click="settings_form.theme = 'light'"
            >
              浅色
            </button>
            <button
              type="button"
              class="sradio"
              :class="{ on: settings_form.theme === 'dark' }"
              @click="settings_form.theme = 'dark'"
            >
              深色
            </button>
          </div>
        </div>

        <!-- 工作区 -->
        <div class="srow">
          <div class="srow__label">
            <span class="srow__title">工作区路径</span>
            <span class="srow__desc">每行一个路径</span>
          </div>
          <el-input
            v-model="settings_form.workspace_paths"
            type="textarea"
            :rows="3"
            placeholder="C:\\Users\\demo\\workspace&#10;D:\\projects"
            size="small"
          />
        </div>
      </div>
      <div class="pacts">
        <button
          v-ripple
          type="button"
          class="pbtn pbtn--primary"
          :disabled="settings_saving"
          @click="handle_save_settings"
        >
          {{ settings_saving ? '保存中…' : '保存设置' }}
        </button>
      </div>
    </section>

    <!-- ========== 弹窗（外观统一，保持功能不变） ========== -->
    <!-- 绑定邮箱 -->
    <el-dialog v-model="email_dialog" title="绑定邮箱" width="440px">
      <el-form label-position="top">
        <el-form-item label="邮箱">
          <el-input v-model="email_form.email" />
        </el-form-item>
        <el-form-item label="邮箱验证码">
          <div class="profile__code-row">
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

    <!-- 修改密码 -->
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

    <!-- 添加 API Key -->
    <el-dialog v-model="key_dialog" title="添加 API Key" width="480px">
      <el-form label-position="top">
        <el-form-item label="提供商">
          <el-radio-group v-model="key_form.provider">
            <el-radio-button value="bailian">百炼</el-radio-button>
            <el-radio-button value="qwen">qwen</el-radio-button>
            <el-radio-button value="deepseek">deepseek</el-radio-button>
            <el-radio-button value="claude">claude</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="别名">
          <el-input v-model="key_form.alias" />
        </el-form-item>
        <el-form-item label="API Key（明文仅本次提交使用）">
          <el-input v-model="key_form.api_key" type="password" show-password />
        </el-form-item>
        <el-form-item label="默认模型名">
          <el-input v-model="key_form.model_name" placeholder="如 qwen3.8-flash" />
        </el-form-item>
        <el-form-item label="自定义 Base URL（可选）">
          <el-input v-model="key_form.base_url" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="key_dialog = false">取消</el-button>
        <el-button type="primary" @click="handle_create_key">添加</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* ============ 节头 ============ */
.phead {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  margin-bottom: var(--sp-3);
}
.phead__label {
  margin: 0;
  font-family: var(--font-cond);
  /* 中文眉标不是纯装饰，最小 12px */
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--text-3);
}
.phead__sep {
  flex: 1;
  height: 1px;
  background: var(--border);
}
.phead .mono {
  font-size: var(--fs-xs);
  color: var(--text-4);
}

/* ============ 字段栏（图纸标题栏风格） ============ */
.pfields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1px;
  background: var(--border);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  overflow: hidden;
}
.pfield {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--sp-3);
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface);
  min-width: 0;
}
.pfield--wide {
  grid-column: 1 / -1;
}
.pfield > span:first-child {
  flex: none;
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--text-3);
}
.pfield b,
.pfield :deep(.el-input) {
  min-width: 0;
  flex: 1;
}
.pfield b {
  text-align: right;
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.pfield__row {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  min-width: 0;
}

/* 内联链接 */
.plink {
  flex: none;
  padding: 2px var(--sp-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-xs);
  color: var(--accent-text);
  transition: background var(--dur-fast) var(--ease-out), border-color var(--dur-fast) var(--ease-out);
}
.plink:hover {
  background: var(--accent-tint);
  border-color: var(--border-accent);
}

/* ============ 操作按钮 ============ */
.pacts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--sp-2);
  margin-top: var(--sp-3);
}
.pbtn {
  height: 30px;
  padding: 0 var(--sp-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-strong);
  background: transparent;
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  color: var(--text-2);
  transition:
    background var(--dur-mid) var(--ease-out),
    border-color var(--dur-mid) var(--ease-out),
    color var(--dur-mid) var(--ease-out),
    transform var(--dur-fast) var(--ease-out);
}
.pbtn:hover {
  background: var(--surface-2);
  color: var(--text);
  border-color: var(--text-3);
}
.pbtn:active {
  transform: translateY(1px) scale(0.985);
}
.pbtn--primary {
  background: var(--accent);
  border-color: transparent;
  color: var(--accent-contrast);
  font-weight: var(--fw-semibold);
}
.pbtn--primary:hover {
  background: var(--accent-hover);
  border-color: transparent;
  color: var(--accent-contrast);
}
.pbtn--danger {
  color: var(--st-error);
  border-color: color-mix(in srgb, var(--st-error) 32%, transparent);
}
.pbtn--danger:hover {
  background: var(--st-error-tint);
  border-color: color-mix(in srgb, var(--st-error) 50%, transparent);
}
.pbtn--small {
  height: 24px;
  padding: 0 var(--sp-2);
  font-size: var(--fs-xs);
}

/* ============ API Key 卡片网格 ============ */
.key-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: var(--sp-3);
}
.keycard {
  /* 外层 section 已是 --surface 卡片，密钥卡沿色阶走一档，不再重复描边 */
  background: var(--surface-2);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-sm);
  overflow: hidden;
  transition: background var(--dur-mid) var(--ease-out);
}
.keycard:hover {
  background: var(--surface-3);
}
.keycard--off {
  opacity: 0.62;
}
.keycard__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--border);
}
.keycard__no {
  font-size: var(--fs-micro);
  letter-spacing: 0.04em;
  color: var(--text-4);
}
.keycard__status {
  padding: 1px var(--sp-2);
  border: 1px solid currentColor;
  border-radius: var(--radius-sm);
  font-family: var(--font-cond);
  /* 状态词是中文（启用/停用），不吃微号豁免 */
  font-size: var(--fs-xs);
  font-weight: var(--fw-bold);
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.keycard__status.is-running {
  color: var(--st-running);
}
.keycard__status.is-idle {
  color: var(--st-idle);
}
.keycard__body {
  padding: var(--sp-2) var(--sp-3) var(--sp-2);
}
.keycard__name {
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.keycard__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--sp-1);
  margin-top: var(--sp-1);
}
.keycard__tag {
  padding: 1px var(--sp-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  letter-spacing: 0.04em;
  color: var(--text-3);
}
.keycard__mask {
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-4);
}
.keycard__acts {
  display: flex;
  gap: var(--sp-1);
  padding: var(--sp-2) var(--sp-3);
  border-top: 1px solid var(--border);
}

/* ============ 空态 ============ */
.pempty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-8) var(--sp-4);
}
.pempty__mark {
  font-size: var(--fs-xl);
  color: var(--text-4);
}
.pempty__title {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text-2);
}
.pempty__desc {
  margin: 0;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3);
}

/* ============ 设置区 ============ */
.sgrid {
  display: flex;
  flex-direction: column;
  gap: 1px;
  background: var(--border);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  overflow: hidden;
}
.srow {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-4);
  padding: var(--sp-3);
  background: var(--surface);
  min-height: 46px;
}
.srow:has(.schecks) {
  align-items: flex-start;
}
.srow.disabled {
  opacity: 0.5;
  pointer-events: none;
}
.srow__label {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}
.srow > .srow__label:first-child {
  flex: none;
  min-width: 110px;
}
.srow__title {
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--text);
}
.srow__desc {
  font-size: var(--fs-xs);
  color: var(--text-4);
}

/* 自定义开关 */
.sw {
  width: 36px;
  height: 20px;
  flex: none;
  padding: 0; /* 否则继承 UA 的 button 默认 1px 6px */
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-strong);
  background: var(--surface-3);
  position: relative;
  transition: background var(--dur-mid) var(--ease-out), border-color var(--dur-mid) var(--ease-out);
}
.sw.on {
  background: var(--accent);
  border-color: transparent;
}
.sw i {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 14px;
  height: 14px;
  background: var(--text);
  border-radius: var(--radius-sm);
  transition: transform var(--dur-mid) var(--ease-out), background var(--dur-mid) var(--ease-out);
}
.sw.on i {
  transform: translateX(16px);
  background: var(--accent-contrast);
}

/* 音量条 */
.vol {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex: none;
}
.vol__track {
  width: 120px;
  height: 4px;
  appearance: none;
  background: var(--surface-3);
  border-radius: var(--radius-sm);
  outline: none;
}
.vol__track::-webkit-slider-thumb {
  appearance: none;
  width: 12px;
  height: 12px;
  border-radius: var(--radius-sm);
  background: var(--accent);
  cursor: pointer;
}
.vol__val {
  width: 28px;
  text-align: right;
  font-size: var(--fs-xs);
  color: var(--text-2);
}

/* 复选 */
.schecks {
  display: flex;
  flex-wrap: wrap;
  gap: var(--sp-2);
}
.scheck {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-1) var(--sp-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-xs);
  color: var(--text-3);
  cursor: pointer;
  transition: background var(--dur-fast) var(--ease-out), border-color var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out);
}
.scheck.on {
  background: var(--accent-tint);
  border-color: var(--border-accent);
  color: var(--accent-text);
}
.scheck input {
  appearance: none;
  width: 12px;
  height: 12px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  margin: 0;
  flex: none;
  background: var(--surface);
  transition: background var(--dur-fast) var(--ease-out), border-color var(--dur-fast) var(--ease-out);
}
.scheck input:checked {
  background: var(--accent);
  border-color: var(--accent);
}
.scheck.on input:checked {
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath d='M3 8l3.5 3.5L13 5' fill='none' stroke='%23fff' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E");
  background-size: 10px;
  background-position: center;
  background-repeat: no-repeat;
}

/* 单选 */
.sradios {
  display: flex;
  gap: var(--sp-2);
}
.sradio {
  height: 26px;
  padding: 0 var(--sp-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-xs);
  color: var(--text-3);
  background: transparent;
  transition: background var(--dur-fast) var(--ease-out), border-color var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out);
}
.sradio.on {
  background: var(--accent-tint);
  border-color: var(--border-accent);
  color: var(--accent-text);
  font-weight: var(--fw-semibold);
}

/* ============ 弹窗内行 ============ */
.profile__code-row {
  display: flex;
  gap: var(--sp-2);
  width: 100%;
}
</style>
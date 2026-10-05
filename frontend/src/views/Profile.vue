<script setup lang="ts">
/**
 * 本文件用途：个人中心（资料、绑邮箱、API Key 管理、播报与界面设置）。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 Profile
 *   - contracts/openapi/java-api.yaml 第三节 user / 第四节 apikey / 第二节 auth（修改密码、绑定邮箱）
 * 主要责任：
 *   1. 展示与更新用户资料（邮箱绑定走验证码流程）；
 *   2. API Key 增删改查（后端仅回显掩码）；
 *   3. 播报开关/音量/场景与界面主题、工作区路径设置。
 * 安全提示：API Key 明文仅在提交时短暂存在于内存，不回显、不写入日志（scaffold_spec 第 10 节）。
 */
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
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
const profile_form = reactive({
  username: '',
  avatar_url: ''
})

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

    <!-- 基本资料 -->
    <section class="verbot-card">
      <h3 class="profile__section-title">基本资料</h3>
      <el-form label-position="top" class="profile__form">
        <el-form-item label="账号（昵称）">
          <el-input v-model="profile_form.username" />
        </el-form-item>
        <el-form-item label="手机号">
          <el-input :model-value="auth.user_profile?.phone ?? ''" disabled />
        </el-form-item>
        <el-form-item label="邮箱">
          <el-input :model-value="auth.user_profile?.email ?? '未绑定'" disabled>
            <template #append>
              <el-button @click="email_dialog = true">绑定/更换</el-button>
            </template>
          </el-input>
        </el-form-item>
        <el-form-item label="头像地址">
          <el-input v-model="profile_form.avatar_url" placeholder="头像 URL" />
        </el-form-item>
      </el-form>
      <div class="profile__actions">
        <el-button type="primary" @click="handle_save_profile">保存资料</el-button>
        <el-button @click="password_dialog = true">修改密码</el-button>
        <el-button type="danger" plain @click="handle_delete_account">注销账号</el-button>
      </div>
    </section>

    <!-- API Key 管理 -->
    <section class="verbot-card">
      <div class="profile__section-head">
        <h3 class="profile__section-title">API Key 管理</h3>
        <el-button type="primary" @click="open_key_dialog">添加 API Key</el-button>
      </div>
      <el-table :data="api_keys" empty-text="暂无 API Key">
        <el-table-column prop="alias" label="别名" width="160" />
        <el-table-column prop="provider" label="提供商" width="120" />
        <el-table-column prop="key_mask" label="Key 掩码" width="200" />
        <el-table-column prop="model_name" label="默认模型" width="180" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.is_active ? 'success' : 'info'" effect="plain">
              {{ row.is_active ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180">
          <template #default="{ row }">
            <el-button size="small" @click="handle_toggle_key(row as ApiKey)">
              {{ row.is_active ? '停用' : '启用' }}
            </el-button>
            <el-button size="small" type="danger" plain @click="handle_delete_key(row.id)">
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <!-- TODO(P1)：更新 model_name / base_url 的编辑弹窗（契约 4.3 支持），当前仅支持启停 -->
    </section>

    <!-- 播报与界面设置 -->
    <section class="verbot-card">
      <h3 class="profile__section-title">播报与界面设置</h3>
      <el-form label-position="top" class="profile__settings">
        <el-form-item label="语音播报">
          <el-switch v-model="settings_form.tts_enabled" />
        </el-form-item>
        <el-form-item label="播报音量">
          <el-slider v-model="settings_form.tts_volume" :min="0" :max="100" />
        </el-form-item>
        <el-form-item label="播报场景">
          <el-checkbox v-model="settings_form.tts_error">出错时</el-checkbox>
          <el-checkbox v-model="settings_form.tts_waiting_input">等待输入时</el-checkbox>
          <el-checkbox v-model="settings_form.tts_done">任务完成时</el-checkbox>
          <el-checkbox v-model="settings_form.tts_status_change">状态变化时</el-checkbox>
        </el-form-item>
        <el-form-item label="主题">
          <el-radio-group v-model="settings_form.theme">
            <el-radio-button value="light">浅色</el-radio-button>
            <el-radio-button value="dark">深色</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="工作区路径（每行一个）">
          <el-input v-model="settings_form.workspace_paths" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <el-button type="primary" :loading="settings_saving" @click="handle_save_settings">
        保存设置
      </el-button>
    </section>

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
.profile__section-title {
  margin: 0 0 var(--verbot-space-md);
  font-size: 15px;
  font-weight: 600;
}

.profile__section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--verbot-space-md);
}

.profile__form {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 0 var(--verbot-space-lg);
}

.profile__actions {
  display: flex;
  gap: var(--verbot-space-sm);
  flex-wrap: wrap;
}

.profile__settings {
  max-width: 560px;
}

.profile__code-row {
  display: flex;
  gap: var(--verbot-space-sm);
  width: 100%;
}
</style>
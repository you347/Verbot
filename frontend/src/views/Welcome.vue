<script setup lang="ts">
/**
 * 本文件用途：P2-A Windows 首次使用引导（/welcome，独立整页，不挂侧栏）。
 *
 * 流程：准备工作环境 → 配置模型并测试连接 → 选择默认工作区 → 选择默认权限 → 第一个只读示例任务。
 * 安全与真实性：
 *   - 不暴露 Java/Python/Docker、端口、Internal API、WebSocket 等服务拓扑；
 *   - 模型连接测试走后端真实 POST /api/v1/models/{id}/test，失败给可行动原因与按钮；
 *   - 第一个任务显式只读（read_only），不会修改用户文件；
 *   - 完全访问永远不会作为默认权限写入本地偏好；每次新任务仍须单独确认。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { getAgentsStatus } from '@/api/agent'
import { testModelConnection } from '@/api/models'
import { pick_directory_native } from '@/api/folderPicker'
import { resolveWorkspace } from '@/api/workspace'
import { useAuthStore } from '@/stores/auth'
import { useModelStore } from '@/stores/model'
import { useProjectStore } from '@/stores/project'
import { useUiStore } from '@/stores/ui'
import { PERMISSION_OPTIONS, type SafePermissionMode } from '@/utils/permission'
import { FIRST_TASK_PROMPT, complete_onboarding } from '@/utils/onboarding'

const router = useRouter()
const auth = useAuthStore()
const model_store = useModelStore()
const project_store = useProjectStore()
const ui = useUiStore()

const step = ref(1)
const step_items = [
  { n: 1, label: '环境' },
  { n: 2, label: '模型' },
  { n: 3, label: '工作区' },
  { n: 4, label: '权限' },
  { n: 5, label: '第一个任务' }
]
const step_titles: Record<number, string> = {
  1: '开始之前，先确认工作环境',
  2: '连接你的模型',
  3: '选择默认工作区',
  4: '选择默认权限',
  5: '准备好开始第一个任务'
}
const step_descs: Record<number, string> = {
  1: 'Verbot 会在本机完成准备工作，不需要你关心背后的服务细节。',
  2: '选择一个默认模型，并测试连接是否正常。',
  3: '工作区是 Agent 可以读写文件的范围，之后也可以再调整。',
  4: '权限决定 Agent 执行操作时是否需要你确认，新任务默认采用这里的设置。',
  5: '先用一个只读任务熟悉流程，它不会修改你的文件。'
}

/* ------------------------------ 环境准备 ------------------------------ */

type CheckState = 'idle' | 'checking' | 'ok' | 'error'
const env_state = ref<'checking' | 'ready' | 'error'>('checking')
const checking_env = ref(false)
const diag = reactive<{ service: CheckState; auth: CheckState; model: CheckState; model_test: CheckState }>({
  service: 'idle',
  auth: 'idle',
  model: 'idle',
  model_test: 'idle'
})
const show_diag = ref(false)

async function check_environment(): Promise<void> {
  if (checking_env.value) return
  checking_env.value = true
  env_state.value = 'checking'
  diag.service = 'checking'
  try {
    await getAgentsStatus()
    env_state.value = 'ready'
    diag.service = 'ok'
    diag.auth = 'ok'
    void preload_setup_data()
  } catch {
    env_state.value = 'error'
    diag.service = 'error'
    diag.auth = auth.isAuthenticated ? 'ok' : 'error'
  } finally {
    checking_env.value = false
  }
}

function go_login(): void {
  void router.push({ name: 'login' })
}

/* ------------------------------ 模型配置与连接测试 ------------------------------ */

const active_models = computed(() => model_store.active_models)
const model_loading = ref(false)
const model_error = ref('')
const selected_model_id = ref<number | null>(null)
const testing_model = ref(false)
const model_test_state = ref<'idle' | 'testing' | 'ok' | 'error'>('idle')
const model_test_message = ref('')
const model_latency = ref(0)

async function load_models(): Promise<void> {
  model_loading.value = true
  model_error.value = ''
  try {
    await model_store.fetchModels(true)
    const list = active_models.value
    if (!list.some((m) => m.id === selected_model_id.value)) {
      selected_model_id.value = list[0]?.id ?? null
    }
    diag.model = list.length ? 'ok' : 'idle'
  } catch (error) {
    model_error.value = error instanceof Error ? error.message : '读取模型配置失败'
  } finally {
    model_loading.value = false
  }
}

watch(selected_model_id, () => {
  model_test_state.value = 'idle'
  model_test_message.value = ''
  model_latency.value = 0
  diag.model_test = 'idle'
})

async function test_model(): Promise<void> {
  const id = selected_model_id.value
  if (id == null || testing_model.value) return
  testing_model.value = true
  model_test_state.value = 'testing'
  model_test_message.value = ''
  try {
    const result = await testModelConnection(id)
    model_latency.value = Number(result.latency_ms) || 0
    model_test_message.value = result.message || (result.ok ? '模型连接正常' : '模型连接失败')
    if (result.ok) {
      model_test_state.value = 'ok'
      diag.model_test = 'ok'
    } else {
      model_test_state.value = 'error'
      diag.model_test = 'error'
    }
  } catch (error) {
    model_test_state.value = 'error'
    diag.model_test = 'error'
    model_test_message.value = error instanceof Error ? error.message : '模型连接失败，请稍后重试'
  } finally {
    testing_model.value = false
  }
}

function go_models(): void {
  void router.push({ name: 'settings_models' })
}

/** 模型管理页只负责选已有 API Key；新增/管理密钥在「账号与安全 → 安全」 */
function go_api_keys(): void {
  void router.push({ name: 'settings_account', hash: '#security' })
}

/* ------------------------------ 默认工作区 ------------------------------ */

const task_projects = computed(() => project_store.task_projects)
const projects_loading = ref(false)
const workspace_error = ref('')
const selected_project_id = ref<number | null>(null)
const creating_workspace = ref(false)
const new_workspace_name = ref('')
const new_workspace_path = ref('')

async function load_projects(): Promise<void> {
  projects_loading.value = true
  workspace_error.value = ''
  try {
    await project_store.load(true, true)
    const list = task_projects.value
    if (!list.some((p) => p.id === selected_project_id.value)) {
      selected_project_id.value = list[0]?.id ?? null
    }
    if (selected_project_id.value != null) project_store.select(selected_project_id.value)
  } catch (error) {
    workspace_error.value = error instanceof Error ? error.message : '读取工作区失败'
  } finally {
    projects_loading.value = false
  }
}

watch(selected_project_id, (id) => {
  project_store.select(id)
})

function basename(path: string): string {
  const parts = String(path ?? '').replace(/\\/g, '/').split('/').filter(Boolean)
  return parts[parts.length - 1] ?? ''
}

async function pick_folder(): Promise<void> {
  workspace_error.value = ''
  const result = await pick_directory_native('选择默认工作区文件夹')
  if (!result.ok) {
    workspace_error.value = '当前环境不支持系统文件夹选择器，请直接填写工作区路径'
    return
  }
  if (!result.path) return
  new_workspace_path.value = result.path
  if (!new_workspace_name.value.trim()) {
    new_workspace_name.value = basename(result.path) || '我的工作区'
  }
}

async function create_workspace(): Promise<void> {
  const raw_path = new_workspace_path.value.trim()
  if (!raw_path) {
    workspace_error.value = '请先选择或填写工作区文件夹路径'
    return
  }
  if (creating_workspace.value) return
  creating_workspace.value = true
  workspace_error.value = ''
  try {
    const resolved = await resolveWorkspace(raw_path)
    const normalized = String(resolved.normalized_path ?? '').trim()
    if (!normalized) {
      workspace_error.value = '无法使用该文件夹，请选择允许范围内的已存在目录'
      return
    }
    const name = new_workspace_name.value.trim() || basename(normalized) || '我的工作区'
    const created = await project_store.create({
      name,
      workspace_path: normalized,
      folders: [{ path: normalized, primary: true }]
    })
    selected_project_id.value = created.id
    project_store.select(created.id)
    new_workspace_name.value = ''
    new_workspace_path.value = ''
  } catch (error) {
    workspace_error.value = error instanceof Error ? error.message : '创建工作区失败，请检查路径'
  } finally {
    creating_workspace.value = false
  }
}

/* ------------------------------ 默认权限 ------------------------------ */

const safe_permission_options = PERMISSION_OPTIONS.filter(
  (opt) => opt.value !== 'danger_full_access'
)
const selected_permission = ref<SafePermissionMode>('workspace_write')

/* ------------------------------ 完成 / 跳过 ------------------------------ */

function finish(open_first_task: boolean): void {
  complete_onboarding({
    default_permission: selected_permission.value,
    model_id: selected_model_id.value,
    project_id: selected_project_id.value
  })
  if (open_first_task && selected_project_id.value != null) {
    project_store.select(selected_project_id.value)
    ui.composer_prefill = FIRST_TASK_PROMPT
    ui.composer_prefill_permission = 'read_only'
    ui.openNewTask()
    void router.replace({ name: 'dashboard' })
    return
  }
  void router.replace({ name: 'dashboard' })
}

function skip(): void {
  complete_onboarding({ default_permission: 'workspace_write' })
  void router.replace({ name: 'dashboard' })
}

/* ------------------------------ 步骤控制 ------------------------------ */

const can_next = computed(() => {
  if (step.value === 1) return env_state.value === 'ready'
  if (step.value === 2) return selected_model_id.value != null && model_test_state.value === 'ok'
  if (step.value === 3) return selected_project_id.value != null
  if (step.value === 4) return Boolean(selected_permission.value)
  return false
})

function next_step(): void {
  if (!can_next.value || step.value >= 5) return
  step.value += 1
  if (step.value === 2 && !model_store.loaded && !model_loading.value) void load_models()
  if (step.value === 3 && !project_store.loaded && !projects_loading.value) void load_projects()
}

function prev_step(): void {
  if (step.value > 1) step.value -= 1
}

function diag_label(value: CheckState): string {
  if (value === 'ok') return '正常'
  if (value === 'error') return '异常'
  if (value === 'checking') return '检查中…'
  return '未检查'
}

async function preload_setup_data(): Promise<void> {
  await Promise.allSettled([load_models(), load_projects()])
}

onMounted(() => {
  void check_environment()
})
</script>

<template>
  <main class="welcome">
    <header class="welcome__top">
      <div class="welcome__brand">
        <span class="welcome__mark" aria-hidden="true">V</span>
        <span>Verbot</span>
      </div>
      <button type="button" class="welcome__skip" data-onboarding-skip @click="skip">
        稍后设置，直接进入
      </button>
    </header>

    <div class="welcome__body">
      <div class="welcome__intro">
        <p class="welcome__eyebrow">首次使用 · {{ step }} / 5</p>
        <h1 class="welcome__title">{{ step_titles[step] }}</h1>
        <p class="welcome__sub">{{ step_descs[step] }}</p>
      </div>

      <ol class="welcome__steps" aria-label="引导步骤">
        <li
          v-for="item in step_items"
          :key="item.n"
          class="welcome__step"
          :class="{ 'is-active': item.n === step, 'is-done': item.n < step }"
          :aria-current="item.n === step ? 'step' : undefined"
        >
          <span class="welcome__step-dot">{{ item.n < step ? '✓' : item.n }}</span>
          <span class="welcome__step-label">{{ item.label }}</span>
        </li>
      </ol>

      <!-- 1. 工作环境 -->
      <section v-if="step === 1" class="wpanel" data-onboarding-step="environment">
        <div class="wstatus" :class="`is-${env_state}`">
          <span class="wstatus__icon" aria-hidden="true">
            <span v-if="env_state === 'checking'" class="wspin" />
            <svg
              v-else-if="env_state === 'ready'"
              width="16"
              height="16"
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
              v-else
              width="16"
              height="16"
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
          <div>
            <strong class="wstatus__title">
              {{
                env_state === 'checking'
                  ? 'Verbot 正在准备工作环境…'
                  : env_state === 'ready'
                    ? '服务已就绪'
                    : '工作环境尚未就绪'
              }}
            </strong>
            <p class="wstatus__desc">
              {{
                env_state === 'checking'
                  ? '正在确认本地工作环境，通常只需要几秒钟。'
                  : env_state === 'ready'
                    ? '本地工作环境已准备完成，可以继续配置模型。'
                    : '暂时无法连接本地工作环境，请按下方建议重试。'
              }}
            </p>
          </div>
        </div>

        <div v-if="env_state === 'error'" class="werror" data-onboarding-env-error>
          <p class="werror__title">可能原因：</p>
          <ul class="werror__list">
            <li>本地服务仍在启动，请稍等片刻</li>
            <li>网络连接中断</li>
            <li>登录状态已失效</li>
          </ul>
          <div class="welcome__actions">
            <button type="button" class="wbtn" data-retry-env @click="check_environment">
              重新测试
            </button>
            <button
              type="button"
              class="wbtn wbtn--ghost"
              data-toggle-diagnostics
              @click="show_diag = !show_diag"
            >
              查看诊断
            </button>
            <button
              v-if="diag.auth === 'error'"
              type="button"
              class="wbtn wbtn--ghost"
              @click="go_login"
            >
              重新登录
            </button>
          </div>
        </div>
      </section>

      <!-- 2. 模型配置与连接测试 -->
      <section v-if="step === 2" class="wpanel" data-onboarding-step="model">
        <p v-if="model_loading" class="whint">正在读取模型配置…</p>
        <div v-else-if="model_error" class="werror">
          <p class="werror__title">读取模型配置失败：{{ model_error }}</p>
          <div class="welcome__actions">
            <button type="button" class="wbtn" @click="load_models">重新检查</button>
            <button type="button" class="wbtn wbtn--ghost" @click="go_models">打开模型设置</button>
          </div>
        </div>
        <template v-else-if="active_models.length">
          <label class="wfield">
            <span class="wfield__label">默认模型</span>
            <select v-model="selected_model_id" class="wfield__select" data-model-select>
              <option v-for="m in active_models" :key="m.id" :value="m.id">
                {{ m.display_name || m.model_name }}
              </option>
            </select>
          </label>
          <div class="welcome__actions">
            <button
              type="button"
              class="wbtn"
              :disabled="testing_model || selected_model_id == null"
              data-test-model
              @click="test_model"
            >
              {{ testing_model ? '正在测试连接…' : '测试模型连接' }}
            </button>
            <button type="button" class="wbtn wbtn--ghost" data-open-models @click="go_models">
              打开模型设置
            </button>
            <button
              type="button"
              class="wbtn wbtn--ghost"
              data-open-api-keys
              @click="go_api_keys"
            >
              管理 API Key
            </button>
          </div>
          <p v-if="model_test_state === 'ok'" class="wok" data-model-ok>
            模型连接正常{{ model_latency > 0 ? ` · ${model_latency} ms` : '' }}
          </p>
          <div v-else-if="model_test_state === 'error'" class="werror" data-model-error>
            <p class="werror__title">{{ model_test_message || '模型连接失败' }}</p>
            <p class="werror__title">可能原因：</p>
            <ul class="werror__list">
              <li>API 地址不可达</li>
              <li>API Key 无效</li>
              <li>模型名称不存在</li>
            </ul>
            <div class="welcome__actions">
              <button type="button" class="wbtn" @click="test_model">重新测试</button>
              <button type="button" class="wbtn wbtn--ghost" @click="go_models">打开模型设置</button>
              <button type="button" class="wbtn wbtn--ghost" @click="go_api_keys">
                管理 API Key
              </button>
              <button
                type="button"
                class="wbtn wbtn--ghost"
                data-toggle-diagnostics
                @click="show_diag = !show_diag"
              >
                查看诊断
              </button>
            </div>
          </div>
        </template>
        <template v-else>
          <p class="wempty">
            还没有启用的模型。请先到「账号与安全 → 安全 → API Key 管理」添加 API Key，再回来添加模型。
          </p>
          <div class="welcome__actions">
            <button type="button" class="wbtn" data-open-api-keys @click="go_api_keys">
              添加 API Key
            </button>
            <button type="button" class="wbtn wbtn--ghost" data-open-models @click="go_models">
              打开模型设置
            </button>
            <button type="button" class="wbtn wbtn--ghost" @click="load_models">重新检查</button>
          </div>
        </template>
      </section>

      <!-- 3. 默认工作区 -->
      <section v-if="step === 3" class="wpanel" data-onboarding-step="workspace">
        <p v-if="projects_loading" class="whint">正在读取工作区…</p>
        <template v-else>
          <div v-if="task_projects.length" class="wchoices">
            <label
              v-for="p in task_projects"
              :key="p.id"
              class="wchoice"
              :class="{ 'is-selected': selected_project_id === p.id }"
            >
              <input v-model="selected_project_id" type="radio" name="welcome-workspace" :value="p.id" />
              <span class="wchoice__body">
                <strong>{{ p.name }}</strong>
                <small>{{ p.workspace_path }}</small>
              </span>
            </label>
          </div>
          <p v-else class="wempty">
            还没有可用的项目工作区。请选择一个文件夹，作为 Agent 的默认工作范围。
          </p>

          <div class="wnew">
            <div class="wnew__row">
              <button type="button" class="wbtn wbtn--ghost" data-pick-folder @click="pick_folder">
                选择文件夹
              </button>
              <input
                v-model="new_workspace_path"
                class="winput"
                type="text"
                placeholder="工作区文件夹路径"
                data-workspace-path
              />
            </div>
            <div class="wnew__row">
              <input
                v-model="new_workspace_name"
                class="winput"
                type="text"
                placeholder="工作区名称（可选）"
              />
              <button
                type="button"
                class="wbtn"
                :disabled="creating_workspace || !new_workspace_path.trim()"
                data-create-workspace
                @click="create_workspace"
              >
                {{ creating_workspace ? '创建中…' : '创建并设为默认' }}
              </button>
            </div>
          </div>
          <p v-if="workspace_error" class="werror__title" role="alert">{{ workspace_error }}</p>
          <p class="whint">工作区只会在允许的目录范围内使用；之后可以在项目设置里更换。</p>
        </template>
      </section>

      <!-- 4. 默认权限 -->
      <section v-if="step === 4" class="wpanel" data-onboarding-step="permission">
        <div class="wchoices">
          <label
            v-for="opt in safe_permission_options"
            :key="opt.value"
            class="wchoice"
            :class="{ 'is-selected': selected_permission === opt.value }"
          >
            <input
              v-model="selected_permission"
              type="radio"
              name="welcome-permission"
              :value="opt.value"
            />
            <span class="wchoice__body">
              <strong>{{ opt.label }}</strong>
              <small>{{ opt.description }}</small>
            </span>
          </label>
        </div>
        <p class="whint">
          完全访问不会作为默认权限；每次新任务都需要单独确认，运行中的任务权限只读展示。
        </p>
      </section>

      <!-- 5. 第一个任务 -->
      <section v-if="step === 5" class="wpanel" data-onboarding-step="first-task">
        <div class="wfirst">
          <span class="wfirst__badge">推荐 · 只读</span>
          <p class="wfirst__prompt">{{ FIRST_TASK_PROMPT }}</p>
          <p class="whint">只读任务只会阅读与分析当前工作区，不会修改你的文件。</p>
        </div>
        <div class="welcome__actions">
          <button
            type="button"
            class="wbtn"
            :disabled="selected_project_id == null"
            data-start-first-task
            @click="finish(true)"
          >
            开始第一个任务
          </button>
          <button type="button" class="wbtn wbtn--ghost" data-finish-welcome @click="finish(false)">
            完成并进入工作台
          </button>
        </div>
        <p v-if="selected_project_id == null" class="whint">
          尚未选择工作区：可以先返回上一步选择，或直接完成并进入工作台。
        </p>
      </section>

      <!-- 诊断（不含服务拓扑/端口/密钥） -->
      <section v-if="show_diag" class="welcome__diag" data-onboarding-diagnostics>
        <h2>诊断信息</h2>
        <ul>
          <li><span>本地服务</span><strong>{{ diag_label(diag.service) }}</strong></li>
          <li>
            <span>账号会话</span>
            <strong>{{ auth.isAuthenticated ? '已登录' : '需要重新登录' }}</strong>
          </li>
          <li>
            <span>模型配置</span>
            <strong>{{ diag.model === 'ok' ? `已启用 ${active_models.length} 个模型` : '待检查' }}</strong>
          </li>
          <li>
            <span>模型连接</span>
            <strong>
              {{
                model_test_state === 'ok'
                  ? '正常'
                  : model_test_state === 'error'
                    ? '未通过'
                    : '未测试'
              }}
            </strong>
          </li>
        </ul>
      </section>

      <footer class="welcome__foot">
        <button v-if="step > 1" type="button" class="wbtn wbtn--ghost" @click="prev_step">
          上一步
        </button>
        <span class="welcome__spacer" />
        <button
          v-if="step < 5"
          type="button"
          class="wbtn"
          :disabled="!can_next"
          data-onboarding-next
          @click="next_step"
        >
          继续
        </button>
      </footer>
    </div>
  </main>
</template>

<style scoped>
.welcome {
  min-height: 100vh;
  background: var(--bg);
  color: var(--text);
  display: flex;
  flex-direction: column;
  font-family: var(--font-ui);
}
.welcome__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 20px 28px;
}
.welcome__brand {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  font-weight: 600;
  letter-spacing: -0.01em;
}
.welcome__mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 8px;
  background: var(--brand);
  color: var(--brand-contrast);
  font-size: 13px;
  font-weight: 700;
}
.welcome__skip {
  border: 0;
  background: transparent;
  color: var(--text-3);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
}
.welcome__skip:hover {
  color: var(--text-2);
  background: var(--surface-hover);
}
.welcome__body {
  width: min(680px, calc(100vw - 32px));
  margin: 0 auto;
  padding: 20px 0 56px;
  display: flex;
  flex-direction: column;
  gap: 22px;
}
.welcome__intro {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.welcome__eyebrow {
  margin: 0;
  font-size: 12px;
  line-height: 18px;
  color: var(--brand);
}
.welcome__title {
  margin: 0;
  font-size: 28px;
  line-height: 38px;
  font-weight: 550;
  letter-spacing: -0.02em;
}
.welcome__sub {
  margin: 0;
  font-size: 14px;
  line-height: 22px;
  color: var(--text-2);
}
.welcome__steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
}
.welcome__step {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-3);
}
.welcome__step-dot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  border: 1px solid var(--border);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.welcome__step.is-active {
  color: var(--text);
}
.welcome__step.is-active .welcome__step-dot {
  border-color: var(--brand);
  color: var(--brand);
  background: var(--brand-tint);
}
.welcome__step.is-done .welcome__step-dot {
  border-color: transparent;
  background: var(--st-done-tint);
  color: var(--st-done);
}
.wpanel {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 20px;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl, 16px);
  background: var(--surface);
}
.wstatus {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.wstatus__icon {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--surface-2);
  color: var(--text-3);
}
.wstatus.is-ready .wstatus__icon {
  background: var(--st-done-tint);
  color: var(--st-done);
}
.wstatus.is-error .wstatus__icon {
  background: var(--st-error-tint);
  color: var(--st-error);
}
.wstatus__title {
  display: block;
  font-size: 15px;
  line-height: 22px;
  font-weight: 600;
}
.wstatus__desc {
  margin: 2px 0 0;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-2);
}
.wspin {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  border: 2px solid var(--border-strong);
  border-top-color: var(--brand);
  animation: wspin 0.9s linear infinite;
}
@keyframes wspin {
  to {
    transform: rotate(360deg);
  }
}
.werror {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 14px;
  border-radius: var(--radius-lg, 12px);
  background: color-mix(in srgb, var(--st-waiting) 8%, var(--surface));
  border: 1px solid color-mix(in srgb, var(--st-waiting) 24%, var(--border));
}
.werror__title {
  margin: 0;
  font-size: 13px;
  line-height: 20px;
  color: var(--text);
}
.werror__list {
  margin: 0;
  padding-left: 18px;
  font-size: 12px;
  line-height: 19px;
  color: var(--text-2);
}
.wok {
  margin: 0;
  padding: 9px 12px;
  border-radius: var(--radius-md, 8px);
  background: var(--st-done-tint);
  color: var(--st-done);
  font-size: 13px;
  line-height: 20px;
}
.wempty {
  margin: 0;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-2);
}
.whint {
  margin: 0;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
}
.wfield {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.wfield__label {
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
}
.wfield__select,
.winput {
  height: 36px;
  width: 100%;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md, 8px);
  background: var(--bg);
  color: var(--text);
  font: inherit;
  font-size: 13px;
  box-sizing: border-box;
}
.winput::placeholder {
  color: var(--text-4);
}
.wfield__select:focus-visible,
.winput:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -1px;
}
.wchoices {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.wchoice {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg, 12px);
  background: transparent;
  cursor: pointer;
  transition:
    border-color 120ms var(--ease-out),
    background 120ms var(--ease-out);
}
.wchoice:hover {
  background: var(--surface-hover);
}
.wchoice.is-selected {
  border-color: var(--border-accent);
  background: var(--brand-tint);
}
.wchoice input {
  margin-top: 3px;
  accent-color: var(--brand);
}
.wchoice__body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.wchoice__body strong {
  font-size: 13px;
  line-height: 20px;
  font-weight: 500;
}
.wchoice__body small {
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
  overflow-wrap: anywhere;
}
.wnew {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 4px;
}
.wnew__row {
  display: flex;
  gap: 8px;
}
.wnew__row .winput {
  flex: 1;
  min-width: 0;
}
.welcome__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.wbtn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 34px;
  padding: 0 14px;
  border: 1px solid transparent;
  border-radius: var(--radius-md, 8px);
  background: var(--brand);
  color: var(--brand-contrast);
  font: inherit;
  font-size: 13px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition:
    background 120ms var(--ease-out),
    opacity 120ms var(--ease-out);
}
.wbtn:hover:not(:disabled) {
  background: var(--brand-hover);
}
.wbtn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.wbtn--ghost {
  background: transparent;
  border-color: var(--border);
  color: var(--text-2);
}
.wbtn--ghost:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}
.wfirst {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 16px;
  border-radius: var(--radius-lg, 12px);
  background: var(--surface-2);
  border: 1px solid var(--border);
}
.wfirst__badge {
  align-self: flex-start;
  padding: 2px 8px;
  border-radius: var(--radius-pill, 999px);
  background: var(--brand-tint-strong);
  color: var(--brand);
  font-size: 11px;
  line-height: 18px;
}
.wfirst__prompt {
  margin: 0;
  font-size: 15px;
  line-height: 24px;
  color: var(--text);
}
.welcome__diag {
  padding: 14px 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg, 12px);
  background: var(--surface-2);
}
.welcome__diag h2 {
  margin: 0 0 8px;
  font-size: 13px;
  font-weight: 600;
}
.welcome__diag ul {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.welcome__diag li {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-2);
}
.welcome__diag strong {
  color: var(--text);
  font-weight: 500;
}
.welcome__foot {
  display: flex;
  align-items: center;
  gap: 8px;
}
.welcome__spacer {
  flex: 1;
}

@media (max-width: 560px) {
  .welcome__top {
    padding: 14px 16px;
  }
  .welcome__title {
    font-size: 24px;
    line-height: 32px;
  }
  .wpanel {
    padding: 16px;
  }
  .wnew__row {
    flex-direction: column;
  }
}
@media (prefers-reduced-motion: reduce) {
  .wspin {
    animation: none;
  }
  .wchoice,
  .wbtn {
    transition: none;
  }
}
</style>

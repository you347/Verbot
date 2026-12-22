<script setup lang="ts">
/**
 * 本文件用途：工作台底部输入条（Composer）—— 26px 圆角输入面 + 底部工具条。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（TaskCreateRequest：agent_id/input_text/command_mode/workspace_path/attachments；
 *     Attachment：type=file 携带 path，type=skill/output 携带 id）
 *   - contracts/ws/events.md（提交后由实时事件填充会话）
 * 参考实现：chatgpt_ui/src/components/Composer.jsx（外形权威：26px 圆角、底部一行工具条、圆形 32px 主键）
 * 真实性约束：
 *   - 发送即调用真实接口（父级决定：等待输入任务走 POST /tasks/{id}/input，否则走 POST /tasks 创建任务）；
 *   - 工作区为「用户主动选择后填入」的上下文，随 POST /tasks 的 workspace_path 提交，不本地造数；
 *   - 附件由「+ 添加文件」经 POST /api/v1/files/upload 真实上传，落盘后以服务端绝对路径
 *     按 Attachment{type:'file', path} 提交（file_name 仅用于 chip 展示）。
 * 能力清单（一个都不能丢）：IME 回车守卫 / 附件上传 / 工作区选择 / 草稿持久化 / 语音入口 / 斜杠与 @ 引用。
 * 工作区选择（工作区选择卡，Qoder 式）：
 *   - 桌面端（Tauri）：系统原生文件夹选择器拿真实绝对路径 → `POST /api/v1/workspaces/resolve`
 *     换成容器路径（宿主根 → /workspaces/<relative>，越界 403）；调用失败回退目录树；
 *   - 浏览器：沿用自研目录树（`WorkspacePicker`，数据源 `GET /api/v1/files/browse`），
 *     网页端无法获取所选文件夹的真实绝对路径，故仍由后端列本机目录；
 *   - 不选 = 默认工作区：chip 显示「默认工作区（首次发送时创建）」，服务端在第一次发送消息时
 *     才在默认根下创建 `yyyyMMdd-HHmmss-xxxx`，前端不再强制要求工作区。
 */
import { computed, nextTick, onMounted, onScopeDispose, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useImeEnter } from '@/composables/useImeEnter'
import { useDictation } from '@/composables/useDictation'
import type { Attachment, PermissionMode } from '@/api/task'
import { uploadFile } from '@/api/file'
import { listSkills } from '@/api/agent'
import { listOutputs } from '@/api/resource'
import { DEFAULT_WORKSPACE_LABEL, resolveWorkspace } from '@/api/workspace'
import { pick_directory_native } from '@/api/folderPicker'
import { is_desktop } from '@/api/desktop'
import WorkspacePicker from '@/components/WorkspacePicker.vue'
import ComposerPlusMenu, {
  type PlusCommand
} from '@/components/workbench/ComposerPlusMenu.vue'
import FileName from '@/components/FileName.vue'
import VoiceComposerGlow from '@/components/effects/VoiceComposerGlow.vue'
import MetalSendButton from '@/components/effects/MetalSendButton.vue'
import ContextBudgetSlider from '@/components/workbench/ContextBudgetSlider.vue'
import ModelArcPickerHost from '@/components/workbench/ModelArcPickerHost.vue'
import ArcSelect from '@/components/workbench/ArcSelect.vue'
import PermissionMenu from '@/components/workbench/PermissionMenu.vue'
import ThinkingLevelSliderHost from '@/components/workbench/ThinkingLevelSliderHost.vue'
import { apply_permission_choice } from '@/utils/permission'

const props = withDefaults(
  defineProps<{
    /** 可选执行 Agent（真实：GET /api/v1/agents） */
    agents: { id: number; name: string }[]
    /**
     * 当前 Agent 可切换的模型（已启用；2026-12-10 多模型切换）。
     * 只作用当前 Agent，切换后下一轮任务生效。
     */
    models?: {
      id: number
      display_name: string
      model_name: string
      context_window?: number
      thinking_mode?: string
      thinking_levels?: string[]
    }[]
    /** 当前 Agent 的思考档位覆盖（null=跟随模型默认） */
    thinking_level?: string | null
    /** 思考档位保存中 */
    thinking_busy?: boolean
    /** 当前模型最大上下文窗口（滑杆上限） */
    context_window?: number
    /** 是否禁用发送 */
    disabled?: boolean
    /** 提交中 */
    submitting?: boolean
    /** 提交语义提示（由父级按场景给出） */
    hint: string
    /** 提交按钮文案（无障碍标签用；视觉上是圆形图标键） */
    submit_label?: string
    /**
     * 当前任务是否正在执行（可停止）。
     * 产品原则「可干预」要求停止按钮在手指可及处 —— 看着 Agent 跑的时候，
     * 不该让人回到列表里去找停止。
     */
    can_stop?: boolean
    /**
     * 停止的两个瞬间（真实状态驱动）：
     *   idle       → 可点「停止」
     *   requested  → 「停止请求已发出」，等服务端回执
     *   stopped    → 「已安全停止」（父级收到 task.status=cancelled 后才传入）
     */
    stop_phase?: 'idle' | 'requested' | 'stopped'
    /**
     * 会话最新一轮仍在执行（planning/executing/retrying）：
     * 后端会以 40001 拒绝新消息，故提前禁用发送（不是报错后重试）。
     */
    send_blocked?: boolean
    /**
     * 会话已确定执行 Agent：输入条只展示、不允许改。
     * P4.5 §8.3 —— 「输入条 Agent/工作区锁定 Session 值」，换 Agent 属于新会话。
     */
    locked_agent?: boolean
    /** 会话已确定工作区：同上，锁定后不可改选 */
    locked_workspace?: boolean
    /** 上下文预算保存中（父级防抖持久化） */
    context_saving?: boolean
    /**
     * 当前任务 ID（工作区文件按任务归属查询）。
     * 新建任务未创建前为 null：＋ 菜单里的「Verbot 的文件」会禁用并说明原因。
     */
    task_id?: number | null
    /** 当前会话标识（为空表示还没进入会话，不显示「压缩上下文」入口） */
    session_id?: string | null
    /** 会话压缩执行中 */
    compact_busy?: boolean
    /** 会话压缩禁用（如任务进行中，自动压缩接管） */
    compact_disabled?: boolean
    /** 压缩禁用原因（按钮 title 与旁注） */
    compact_hint?: string
    /** 当前未结束任务的实际权限（后端任务记录；运行中只读展示） */
    current_permission_mode?: PermissionMode | null
    /** 当前任务未结束（含 waiting_input）：权限只读，不允许在输入条修改 */
    permission_locked?: boolean
  }>(),
  {
    disabled: false,
    submitting: false,
    submit_label: '发送',
    can_stop: false,
    stop_phase: 'idle',
    send_blocked: false,
    locked_agent: false,
    locked_workspace: false,
    context_saving: false,
    thinking_level: null,
    thinking_busy: false,
    session_id: null,
    compact_busy: false,
    compact_disabled: false,
    compact_hint: '',
    context_window: 128_000,
    models: () => [],
    task_id: null,
    current_permission_mode: null,
    permission_locked: false
  }
)

const emit = defineEmits<{
  submit: [text: string]
  stop: []
  /** 切换当前 Agent 的模型（父级负责持久化到 Agent；下一轮任务生效） */
  'model-change': [model_id: number | null]
  /** 当前 Agent 的上下文预算变化（父级防抖持久化；null=清除） */
  'context-change': [value: number | null]
  /** 当前 Agent 的思考档位变化（null=跟随模型默认） */
  'thinking-change': [level: string | null]
  /** ＋ 菜单里的区域命令：由父级打开右栏对应标签 */
  'open-zone': [zone: 'sidechat' | 'browser' | 'spec', seed?: string]
  /** 压缩当前会话上下文（父级调用 POST /sessions/{id}/compact） */
  'compact-context': []
}>()

const router = useRouter()

/** 中文选字安全：IME 期间的 Enter 既不发送也不补全 */
const ime = useImeEnter()

/** 双向绑定：执行 Agent / 工作区 / 命令模式 / 输入文本 / 附件 */
const agent_id = defineModel<number | null>('agent_id', { default: null })
/** 当前 Agent 的模型 ID（null=旧口径/未绑定；切换经父级持久化到 Agent） */
const model_id = defineModel<number | null>('model_id', { default: null })
/** 当前 Agent 的上下文预算（null=默认；0=清除哨兵由父级转换） */
const max_context_tokens = defineModel<number | null>('max_context_tokens', { default: null })
const workspace_path = defineModel<string>('workspace_path', { default: '' })
const mode = defineModel<'plan' | 'goal'>('mode', { default: 'goal' })
/** 本次任务权限草稿（默认手动审批；运行中任务权限用 current_permission_mode 只读展示） */
const permission_mode = defineModel<PermissionMode>('permission_mode', {
  default: 'workspace_write'
})
const text = defineModel<string>('text', { default: '' })
/** 任务附件（真实：TaskDetail.attachments 初始化，用户可增删） */
const attachments = defineModel<Attachment[]>('attachments', { default: () => [] })

/** 隐藏的原生文件选择器（附件上传） */
const file_input = ref<HTMLInputElement | null>(null)
/** 附件上传中（上传为异步，按钮据此禁用并提示） */
const uploading = ref(false)
/** 工作区内联编辑态 */
const ws_input = ref<HTMLInputElement | null>(null)
const ws_editing = ref(false)
const ws_draft = ref('')

/** 有内容时发送键可点；无内容时主键变成语音入口（clone 行为） */
const has_text = computed(() => text.value.trim().length > 0)

/* ------------------------------ 模型切换 ------------------------------ */

/** 无 Agent 或没有可用模型时禁用（切换只作用当前 Agent） */
const model_disabled = computed(() => agent_id.value == null || props.models.length === 0)

const model_placeholder = computed(() => {
  if (agent_id.value == null) return '选择模型'
  if (!props.models.length) return '未添加模型'
  return '默认模型'
})

const model_title = computed(() => {
  if (agent_id.value == null) return '先选择 Agent，再切换模型'
  if (!props.models.length) return '还没有可用模型，请先到「模型管理」添加'
  return '切换当前 Agent 的模型（下一轮任务生效）'
})

/* --------------------------- Agent / 权限（弧形选择） --------------------------- */

const agent_arc_options = computed(() =>
  props.agents.map((agent) => ({ value: String(agent.id), label: agent.name }))
)

const current_agent_name = computed(
  () => props.agents.find((agent) => agent.id === agent_id.value)?.name ?? '选择 Agent'
)

/**
 * 权限菜单展示值：
 * - 当前任务未结束 → 只读展示后端任务记录的真实权限；
 * - 新任务 / 已结束会话 → 展示本次任务权限草稿。
 */
const permission_menu_value = computed<PermissionMode>(() =>
  props.permission_locked && props.current_permission_mode
    ? props.current_permission_mode
    : permission_mode.value
)

const permission_unknown = computed(
  () => props.permission_locked && !props.current_permission_mode
)

/** 输入条脚注的权限提示：与实际权限语义一致，避免完全访问时仍写「逐步确认」 */
const permission_note = computed(() => {
  if (props.permission_locked) {
    return permission_menu_value.value === 'danger_full_access'
      ? '当前任务为完全访问（不经审批），仅本任务生效'
      : '当前任务权限运行中不可修改，继续回答沿用原权限'
  }
  return permission_menu_value.value === 'danger_full_access'
    ? '完全访问仅本次任务生效，高风险操作不经审批'
    : '高风险操作会逐步确认'
})

function on_agent_pick(value: string): void {
  const next = Number(value)
  if (Number.isFinite(next)) agent_id.value = next
}

/** 脚注主句：空态补快捷键，会话态只留当前语义提示 */
const foot_lead = computed(() => {
  const parts: string[] = []
  if (props.task_id == null) parts.push('Enter 发送 · Shift+Enter 换行')
  if (props.hint) parts.push(props.hint)
  return parts.join(' · ')
})

/* --------------------------- 模型 / 思考强度面板 --------------------------- */

/** 悬停/点击弹出状态 */
const model_menu_open = ref(false)
let open_timer: ReturnType<typeof setTimeout> | null = null
let close_timer: ReturnType<typeof setTimeout> | null = null

/** 当前模型元数据（上下文窗口/思考档位由模型管理配置） */
const current_model = computed(
  () => props.models.find((item) => item.id === model_id.value) ?? null
)

const current_levels = computed(() => current_model.value?.thinking_levels ?? [])

/** 模型默认档位：优先 medium，否则取中间档（与后端「档位中间值」口径一致） */
const default_level = computed(() => {
  const levels = current_levels.value
  if (!levels.length) return ''
  if (levels.includes('medium')) return 'medium'
  return levels[Math.floor((levels.length - 1) / 2)]
})

const level_labels: Record<string, string> = {
  off: '关',
  low: '低',
  medium: '中',
  high: '高',
  xhigh: '极高'
}

const effective_level = computed(() => props.thinking_level || default_level.value)

const current_level_label = computed(() => {
  if (!current_levels.value.length) return ''
  return props.thinking_level ? level_labels[props.thinking_level] ?? props.thinking_level : '默认'
})

/** 上下文窗口展示：128K / 300K / 1M */
function format_context(tokens?: number): string {
  const value = Number(tokens || 0)
  if (value <= 0) return '—'
  if (value >= 1_000_000) {
    const millions = value / 1_000_000
    return `${Number.isInteger(millions) ? millions : millions.toFixed(1)}M`
  }
  return `${Math.round(value / 1000)}K`
}

function clear_timers(): void {
  if (open_timer !== null) clearTimeout(open_timer)
  if (close_timer !== null) clearTimeout(close_timer)
  open_timer = null
  close_timer = null
}

function schedule_open(): void {
  if (model_disabled.value) return
  clear_timers()
  open_timer = setTimeout(() => {
    model_menu_open.value = true
  }, 120)
}

function schedule_close(): void {
  clear_timers()
  close_timer = setTimeout(() => {
    model_menu_open.value = false
  }, 220)
}

function toggle_menu(): void {
  if (model_disabled.value) return
  clear_timers()
  model_menu_open.value = !model_menu_open.value
}

/** 选择模型：写入 v-model 并通知父级持久化 */
function choose_model(next: number): void {
  if (next === model_id.value) {
    model_menu_open.value = false
    return
  }
  model_id.value = next
  emit('model-change', next)
  model_menu_open.value = false
}

/* ------------------------- 模型弧形选择器（ArcPicker） ------------------------- */
/** 滚动经过的模型先高亮；停 260ms 才真正切换，避免每格发一次请求 */
const arc_model_id = ref<number | null>(null)
let arc_timer: ReturnType<typeof setTimeout> | null = null

const arc_options = computed(() =>
  props.models.map((m) => ({ value: String(m.id), label: m.display_name }))
)

function on_arc_change(value: string): void {
  const next = Number(value)
  if (!Number.isFinite(next)) return
  arc_model_id.value = next
  if (arc_timer) clearTimeout(arc_timer)
  arc_timer = setTimeout(() => {
    arc_timer = null
    const target = arc_model_id.value
    if (target == null || target === model_id.value) return
    model_id.value = target
    emit('model-change', target)
  }, 260)
}

onScopeDispose(() => {
  if (arc_timer) clearTimeout(arc_timer)
})

/** 选择思考档位（null=清除覆盖，跟随模型默认）；close=false 用于滑杆连续调节 */
function pick_level(level: string | null, close = true): void {
  // 不因保存中而丢弃档位：父级已做乐观更新 + 防抖落库，
  // 这里拦截会让拖动经过的档位消失（表现为滑杆拖不动）。
  emit('thinking-change', level)
  if (close) model_menu_open.value = false
}

/** 滑杆档位下标 → 档位值（不关闭面板，便于连续比较） */
function on_level_index(index: number): void {
  const level = current_levels.value[index]
  if (!level) return
  pick_level(level, false)
}

/** 去模型管理配置档位/上下文窗口 */
function go_models(): void {
  model_menu_open.value = false
  void router.push('/models')
}

function on_outside_click(): void {
  model_menu_open.value = false
}

/** 停止按钮文案（两个瞬间必须分开，不许一次跳到底） */
const stop_label = computed(() => {
  if (props.stop_phase === 'requested') return '停止请求已发出'
  if (props.stop_phase === 'stopped') return '已安全停止'
  return '停止'
})

/** 附件展示名（上传回填的文件名优先，退化为路径 basename / 附件 ID） */
function attachment_label(item: Attachment): string {
  if (item.name) {
    return item.name
  }
  if (item.path) {
    const parts = item.path.split(/[\\/]/)
    return parts[parts.length - 1] || item.path
  }
  return item.id != null ? `附件 #${item.id}` : item.type
}

/** 附件类型的中文名（契约 type：file / skill / output） */
function attach_type_label(type: string): string {
  if (type === 'file') return '文件'
  if (type === 'skill') return '技能'
  if (type === 'output') return '产出'
  return type
}

/** 工作区展示名：绝对路径太长，工具条上只显示最后一段 */
const workspace_leaf = computed(() => {
  const p = workspace_path.value
  if (!p) return ''
  const parts = p.split(/[\\/]/).filter(Boolean)
  return parts[parts.length - 1] || p
})

/** chip 上的工作区文本：未选时只显示「默认工作区」，完整说明走 title */
const workspace_chip_text = computed(() =>
  workspace_path.value ? workspace_leaf.value : DEFAULT_WORKSPACE_LABEL
)

/* ------------------------------ 工作区 ------------------------------ */

/**
 * 把任意来源（原生选择器 / 目录树 / 手动输入）的路径交给后端解析：
 * 宿主 → 容器映射 + 白名单校验都在 `POST /api/v1/workspaces/resolve`。
 *
 * @returns 规范化后的工作区；解析失败返回 null（不写入、不破坏已有值）
 */
async function resolve_workspace_path(raw: string): Promise<string | null> {
  const text = raw.trim()
  if (!text) return ''
  try {
    const data = await resolveWorkspace(text)
    return data.normalized_path ?? ''
  } catch (error) {
    ElMessage.warning(error instanceof Error ? error.message : '该目录不在允许的工作区范围内')
    return null
  }
}

/** 进入手动编辑：填入当前值并聚焦选中，便于补全绝对路径 */
async function start_edit_ws(): Promise<void> {
  if (props.locked_workspace) return
  ws_draft.value = workspace_path.value
  ws_editing.value = true
  await nextTick()
  ws_input.value?.focus()
  ws_input.value?.select()
}

/** 提交手动编辑（经后端解析：容器路径透传，宿主路径映射后越界即拒绝） */
function commit_ws(): void {
  if (!ws_editing.value) return
  const draft = ws_draft.value.trim()
  ws_editing.value = false
  if (!draft) {
    workspace_path.value = ''
    return
  }
  void resolve_workspace_path(draft).then((normalized) => {
    if (normalized) workspace_path.value = normalized
  })
}

/** 路径里可能敲中文，选字中的 Enter 不能算「提交编辑」 */
function on_ws_keydown(event: KeyboardEvent): void {
  if (event.key !== 'Enter' || ime.is_ime_busy(event)) return
  event.preventDefault()
  commit_ws()
}

/** 清除工作区 */
function clear_ws(): void {
  if (props.locked_workspace) return
  workspace_path.value = ''
  ws_editing.value = false
}

/* ------------------------------ 权限模式 ------------------------------ */

/** 切换本次任务权限：完全访问每次单独确认，取消则保持原值 */
async function on_permission_pick(value: PermissionMode): Promise<void> {
  const next = await apply_permission_choice(
    permission_mode.value,
    value,
    (message, title) =>
      ElMessageBox.confirm(message, title, {
        type: 'warning',
        confirmButtonText: '开启',
        cancelButtonText: '取消'
      })
  )
  permission_mode.value = next
}

/** 目录树选择器显隐 */
const picker_open = ref(false)

/**
 * 点击工作区按钮。
 *
 * 桌面端优先原生文件夹选择器（真实宿主绝对路径 → resolve 换容器路径）；
 * 非桌面环境、或原生对话框不可用时回退到目录树（数据源 GET /files/browse）。
 */
async function pick_workspace(): Promise<void> {
  if (props.locked_workspace) return
  // 桌面端：只用系统文件夹选择器（可新建文件夹、可选任意本地盘）；
  // 浏览器：浏览器安全模型拿不到绝对路径，才回退到服务端目录树。
  if (is_desktop()) {
    const native = await pick_directory_native()
    if (!native.ok) {
      ElMessage.error('系统文件夹选择器不可用，请重启桌面端后重试')
      return
    }
    // 用户取消：保持原值
    if (!native.path) return
    const normalized = await resolve_workspace_path(native.path)
    if (normalized) {
      workspace_path.value = normalized
      ws_editing.value = false
    }
    // 解析失败：错误提示已由 resolve_workspace_path 给出，不再回退容器目录树
    return
  }
  picker_open.value = true
}

/** 目录树选中回调（浏览器兜底路径；同样过一次后端解析，保证落库值是 canonical） */
function on_workspace_picked(path: string): void {
  ws_editing.value = false
  if (!path.trim()) return
  void resolve_workspace_path(path).then((normalized) => {
    // 解析失败：不写入，保留原值（提示已由 resolve_workspace_path 给出）
    if (normalized) workspace_path.value = normalized
  })
}

/* ------------------------------ 附件 ------------------------------ */

/** 点击「添加文件」：调起原生文件选择（上传中禁用，避免并发重入） */
function pick_files(): void {
  if (uploading.value) return
  file_input.value?.click()
}

/** 逐个真实上传（POST /files/upload），成功后按 Attachment{type:'file', path} 追加 chip */
async function upload_files(files: File[]): Promise<void> {
  if (!files.length) return
  if (uploading.value) {
    ElMessage.info('文件正在上传，请稍候再试')
    return
  }
  uploading.value = true
  const added: Attachment[] = []
  let failed = 0
  try {
    for (const f of files) {
      try {
        const data = await uploadFile(f)
        added.push({ type: 'file', path: data.file_path, name: data.file_name })
      } catch {
        failed += 1
      }
    }
    if (added.length) {
      attachments.value = [...attachments.value, ...added]
    }
  } finally {
    uploading.value = false
  }
  if (failed > 0) {
    ElMessage.error(failed === files.length ? '文件上传失败' : `${failed} 个文件上传失败`)
  }
}

/** 文件选择结果：交给统一上传入口 */
function on_files_picked(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  void upload_files(files)
}

/** 剪贴板粘贴文件（截图/复制的文件）作为附件 */
function on_paste(event: ClipboardEvent): void {
  const data = event.clipboardData
  if (!data) return
  const files: File[] = Array.from(data.files ?? [])
  if (!files.length) {
    for (const item of Array.from(data.items ?? [])) {
      if (item.kind !== 'file') continue
      const f = item.getAsFile()
      if (f) files.push(f)
    }
  }
  if (!files.length) return
  event.preventDefault()
  void upload_files(files)
}

/** 拖拽文件到聊天框作为附件 */
const is_dragging = ref(false)
let drag_depth = 0

function has_drag_files(event: DragEvent): boolean {
  return Array.from(event.dataTransfer?.types ?? []).includes('Files')
}

function on_drag_enter(event: DragEvent): void {
  if (!has_drag_files(event)) return
  event.preventDefault()
  drag_depth += 1
  is_dragging.value = true
}

function on_drag_over(event: DragEvent): void {
  if (!has_drag_files(event)) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy'
  is_dragging.value = true
}

function on_drag_leave(event: DragEvent): void {
  if (!has_drag_files(event)) return
  drag_depth = Math.max(0, drag_depth - 1)
  if (drag_depth === 0) is_dragging.value = false
}

function on_drop(event: DragEvent): void {
  const files = Array.from(event.dataTransfer?.files ?? [])
  drag_depth = 0
  is_dragging.value = false
  if (!files.length) return
  event.preventDefault()
  void upload_files(files)
}

/** 移除某个附件 chip */
function remove_attachment(index: number): void {
  attachments.value = attachments.value.filter((_, i) => i !== index)
}

/* ==========================================================================
 * ＋ 菜单：上传附件 / 文件 / 产物 / 命令 / 插件 / 技能
 * --------------------------------------------------------------------------
 * 菜单位置按 ＋ 按钮的视口坐标计算（fixed），避免被输入面或滚动容器裁切。
 * 所有条目都对应真实动作或真实接口；没有后端的插件入口明确标注，不造假数据。
 * ========================================================================== */

const plus_open = ref(false)
const plus_btn = ref<HTMLButtonElement | null>(null)
const plus_anchor = ref({ left: 12, bottom: 96 })

function toggle_plus(): void {
  if (plus_open.value) {
    plus_open.value = false
    return
  }
  const rect = plus_btn.value?.getBoundingClientRect()
  if (rect) {
    // 菜单宽度：宽屏是「根菜单 + 子菜单」并排（约 444px），窄屏改为上下堆叠（约 280px）。
    // 先按更宽的形态留出空间，避免悬停子菜单时溢出右边缘。
    const menu_width = window.innerWidth < 640 ? 288 : 452
    plus_anchor.value = {
      left: Math.max(8, Math.min(rect.left, window.innerWidth - menu_width)),
      bottom: Math.max(8, window.innerHeight - rect.top + 10)
    }
  }
  plus_open.value = true
}

function close_plus(): void {
  plus_open.value = false
}

function on_plus_pick_files(): void {
  pick_files()
}

function on_plus_attach(attachment: Attachment): void {
  add_attachment(attachment)
}

/** 命令子菜单：Plan/Goal 改输入条模式，其余交给父级打开右栏标签 */
function on_plus_command(command: PlusCommand): void {
  if (command === 'plan' || command === 'goal') {
    mode.value = command
    return
  }
  const seed = command === 'spec' ? text.value.trim() : undefined
  emit('open-zone', command, seed || undefined)
}

/** 菜单里的页面入口（插件市场）：关闭菜单并跳转 */
function on_plus_navigate(path: string): void {
  close_plus()
  void router.push(path)
}

function on_plus_window_resize(): void {
  if (plus_open.value) plus_open.value = false
}

onMounted(() => window.addEventListener('resize', on_plus_window_resize))
onScopeDispose(() => window.removeEventListener('resize', on_plus_window_resize))

// 模型/思考面板：点击页面其它位置收起（面板内部用 click.stop 阻止冒泡）
onMounted(() => document.addEventListener('click', on_outside_click))
onScopeDispose(() => document.removeEventListener('click', on_outside_click))

/* ==========================================================================
 * 输入条内联菜单：`/` 斜杠命令 与 `@` 上下文引用
 * --------------------------------------------------------------------------
 * 这两样是主流 Agent 客户端的共同语法（Claude Code / Codex / Trae / Cursor）：
 *   /  声明"我要对会话本身做一件事"（切模式、清空、选文件）
 *   @  声明"这条指令要带上某个已有对象"（产出文件、技能）
 * 二者共用一个弹层，避免在输入条里堆两套交互。
 * ========================================================================== */

type MenuKind = 'none' | 'at' | 'slash'

/** 菜单里的一行 */
interface MenuItem {
  key: string
  /** 主标签 */
  label: string
  /** 右侧等宽元信息 */
  meta: string
  /** 左侧角标（2–4 字符） */
  badge: string
  run: () => void
}

/** 同页可能挂两个 Composer（空态/会话态），id 必须实例唯一 */
let composer_instance_seq = 0
composer_instance_seq += 1
const composer_id = `composer-${composer_instance_seq}`
const slash_list_id = `${composer_id}-slash-list`
const at_list_id = `${composer_id}-at-list`

const menu_kind = ref<MenuKind>('none')
const active_menu_list_id = computed(() =>
  menu_kind.value === 'slash' ? slash_list_id : at_list_id
)
function menu_option_id(index: number): string {
  return `${active_menu_list_id.value}-opt-${index}`
}
/** 触发符之后的查询串（用于过滤） */
const menu_query = ref('')
const menu_index = ref(0)

/** @ 引用的候选（真实数据：产出 + 技能），首次触发时懒加载 */
const at_pool = ref<{ label: string; meta: string; badge: string; attach: Attachment }[]>([])
const at_loading = ref(false)
const at_loaded = ref(false)

/** 斜杠命令：全部是输入条自己就能完成的动作，不需要父级配合 */
const slash_items: MenuItem[] = [
  {
    key: 'plan',
    label: '/plan',
    meta: '只读调研 + 计划 + 提问（不写文件）',
    badge: 'P',
    run: () => {
      mode.value = 'plan'
    }
  },
  {
    key: 'goal',
    label: '/goal',
    meta: '直接执行到完成（默认）',
    badge: 'G',
    run: () => {
      mode.value = 'goal'
    }
  },
  {
    key: 'file',
    label: '/file',
    meta: '上传文件作为附件',
    badge: 'F',
    run: () => pick_files()
  },
  {
    key: 'workspace',
    label: '/workspace',
    meta: '选择工作区目录',
    badge: 'W',
    run: () => pick_workspace()
  },
  {
    key: 'clear',
    label: '/clear',
    meta: '清空当前输入',
    badge: 'C',
    run: () => {
      text.value = ''
    }
  }
]

/** 当前可选项（已按查询串过滤） */
const menu_items = computed<MenuItem[]>(() => {
  const q = menu_query.value.toLowerCase()
  if (menu_kind.value === 'slash') {
    return slash_items.filter((i) => !q || i.label.toLowerCase().includes(q) || i.meta.includes(q))
  }
  if (menu_kind.value === 'at') {
    return at_pool.value
      .filter((i) => !q || i.label.toLowerCase().includes(q) || i.meta.toLowerCase().includes(q))
      .slice(0, 8)
      .map((i) => ({
        key: `${i.attach.type}-${i.attach.id ?? i.attach.path}`,
        label: i.label,
        meta: i.meta,
        badge: i.badge,
        run: () => add_attachment(i.attach)
      }))
  }
  return []
})

/** 懒加载 @ 候选：产出文件 + 技能 */
async function load_at_pool(): Promise<void> {
  if (at_loaded.value || at_loading.value) return
  at_loading.value = true
  try {
    const [outputs, skills] = await Promise.all([
      listOutputs({ size: 20 }).catch(() => ({ records: [], total: 0, page: 1, size: 20 })),
      listSkills().catch(() => [])
    ])
    const rows: { label: string; meta: string; badge: string; attach: Attachment }[] = []
    for (const o of outputs.records ?? []) {
      rows.push({
        label: o.file_name,
        meta: `${o.file_type ?? 'file'} · 产出 #${o.id}`,
        badge: 'OUT',
        // 契约：type=output 携带 id；同时带 path 以便后端按路径引用
        attach: { type: 'output', id: o.id, path: o.file_path, name: o.file_name }
      })
    }
    for (const sk of skills) {
      rows.push({
        label: sk.name,
        meta: `${sk.skill_code} · ${sk.phase}`,
        badge: 'SKL',
        attach: { type: 'skill', id: sk.id, name: sk.name }
      })
    }
    at_pool.value = rows
    at_loaded.value = true
  } finally {
    at_loading.value = false
  }
}

/** 追加一个附件 chip（去重：同 type + 同 id/路径只保留一个） */
function add_attachment(item: Attachment): void {
  const exists = attachments.value.some(
    (a) => a.type === item.type && (item.id != null ? a.id === item.id : a.path === item.path)
  )
  if (!exists) attachments.value = [...attachments.value, item]
}

/**
 * 根据光标位置识别触发符。
 * 只在"词首"触发：`/` 必须在第 0 位，`@` 必须位于行首或空白之后 ——
 * 否则邮箱里的 @、路径里的 / 都会误触发。
 */
function detect_trigger(): void {
  const el = textarea_ref.value
  if (!el) return
  const caret = el.selectionStart ?? 0
  // 读 DOM 的 value：input 事件里 v-model 的同步顺序不可依赖
  const before = el.value.slice(0, caret)

  const slash = /(^|\s)\/([^\s]*)$/.exec(before)
  if (slash) {
    menu_kind.value = 'slash'
    menu_query.value = slash[2] ?? ''
    menu_index.value = 0
    return
  }

  const at = /(^|\s)@([^\s]*)$/.exec(before)
  if (at) {
    menu_kind.value = 'at'
    menu_query.value = at[2] ?? ''
    menu_index.value = 0
    void load_at_pool()
    return
  }

  close_menu()
}

function close_menu(): void {
  menu_kind.value = 'none'
  menu_query.value = ''
  menu_index.value = 0
}

/** 把触发符及其查询串从输入里抹掉（选中菜单项后调用） */
function strip_trigger(): void {
  const el = textarea_ref.value
  const raw = el?.value ?? text.value
  const caret = el?.selectionStart ?? raw.length
  const before = raw.slice(0, caret)
  const after = raw.slice(caret)
  const pattern = menu_kind.value === 'slash' ? /(^|\s)\/[^\s]*$/ : /(^|\s)@[^\s]*$/
  text.value = before.replace(pattern, '$1') + after
  void nextTick(auto_resize)
}

/** 选中当前项 */
function accept_menu(): void {
  const item = menu_items.value[menu_index.value]
  if (!item) {
    close_menu()
    return
  }
  strip_trigger()
  close_menu()
  item.run()
  textarea_ref.value?.focus()
}

/**
 * 键盘：
 *   - Enter 发送（IME 选字时除外）；Shift+Enter 换行；
 *   - Ctrl/⌘+Enter 兼容旧习惯，仍是发送；
 *   - Esc 依次关闭 ＋ 菜单 / 斜杠菜单、取消听写、停止执行中的任务；
 *   - 斜杠 / @ 菜单打开时，↑↓ 选择、Enter/Tab 确认。
 */
function on_keydown(event: KeyboardEvent): void {
  // 选字那一下的 Enter 意思是「确认候选词」，既不发送也不能补全菜单
  if (event.key === 'Enter' && ime.is_ime_busy(event)) return

  if (event.key === 'Escape') {
    if (plus_open.value) {
      event.preventDefault()
      close_plus()
      return
    }
    if (menu_kind.value !== 'none') {
      event.preventDefault()
      close_menu()
      return
    }
    // 听写中按 Esc：取消本次听写（不写 text.value、不清草稿、不禁用输入框）
    if (dictation_phase.value !== 'idle') {
      event.preventDefault()
      cancel_dictation()
      return
    }
    // 执行中按 Esc：停止任务（与主键停止同一入口）
    if (props.can_stop && props.stop_phase === 'idle') {
      event.preventDefault()
      emit('stop')
      return
    }
    return
  }

  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
    event.preventDefault()
    submit()
    return
  }

  // 斜杠 / @ 菜单打开时，方向键与 Enter 优先服务菜单
  if (menu_kind.value !== 'none') {
    const count = menu_items.value.length
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      if (count) menu_index.value = (menu_index.value + 1) % count
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      if (count) menu_index.value = (menu_index.value - 1 + count) % count
    } else if (event.key === 'Enter' || event.key === 'Tab') {
      event.preventDefault()
      accept_menu()
    }
    return
  }

  // 聊天输入：Enter 发送，Shift+Enter 换行
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    submit()
  }
}

function submit(): void {
  // 会话最新一轮仍在执行时后端会 40001；这里直接不发（Ctrl+Enter 同规则）
  if (props.disabled || props.submitting || props.send_blocked) return
  const value = text.value.trim()
  if (!value) return
  emit('submit', value)
  text.value = ''
  if (plus_open.value) plus_open.value = false
}

/** 主键（圆形 32px）：有内容 → 发送；无内容 → 置灰禁用（听写走左侧麦克风键） */
function primary_action(): void {
  // 保持 can_stop 优先：任务可停止时主键就是停止键，听写不得抢走它（语义不改）
  if (props.can_stop) {
    if (props.stop_phase === 'idle') emit('stop')
    return
  }
  if (has_text.value) submit()
}

/**
 * 主键的无障碍文案：执行中=停止文案；听写中=停止并转写；识别中=识别中；有字=发送。
 * 优先级：can_stop > 听写相位 > 有字/发送（见 PET-4 报告「优先级」一节）。
 */
const primary_label = computed(() => {
  if (props.can_stop) return stop_label.value
  if (dictation_phase.value === 'recording') return '停止并转写'
  if (dictation_phase.value === 'uploading') return '正在完成识别…'
  if (!has_text.value) return '发送（请先输入内容）'
  return props.send_blocked
    ? '会话最新一轮仍在执行，请等待完成或先停止'
    : props.submit_label || '发送'
})

/** 主键视觉态：发送 / 停止 / 待处理 / 被阻断 / 语音 */
const send_mode = computed<'send' | 'stop' | 'voice' | 'pending' | 'blocked'>(() => {
  if (props.can_stop) return 'stop'
  if (has_text.value && props.send_blocked) return 'blocked'
  if (props.submitting) return 'pending'
  return 'send'
})
const send_disabled = computed(() => {
  if (props.can_stop) return props.stop_phase !== 'idle'
  if (!has_text.value) return true
  return props.disabled || props.submitting || props.send_blocked
})

/* ==========================================================================
 * 内联听写（评审 §9 / PET-4）：麦克风 → 文字插光标处
 * --------------------------------------------------------------------------
 * 铁律（评审 §11）：输入框永不禁用、绝不自动发送、绝不跳页。
 * 听写只做一件事——把识别文本写到光标处，剩下的交给用户。
 * ========================================================================== */

/** 中文输入法组合期：此时写 text.value 会打断候选词（评审 §11.5 第 5 条） */
const is_composing = ref(false)
/** 组合期到达的听写文本先暂存，compositionend 之后才落地 */
let pending_dictation = ''

const {
  phase: dictation_phase,
  partial: dictation_partial,
  error: dictation_error,
  level_getter: dictation_level_getter,
  start: start_dictation,
  stop: stop_dictation,
  cancel: cancel_dictation
} = useDictation({ on_final: insert_dictated })

/** 错误提示 3s 自动消失（卡动作 8）：只清文案，不动相位、不禁用输入框 */
let dictation_error_timer: ReturnType<typeof setTimeout> | null = null
watch(dictation_error, (message) => {
  if (dictation_error_timer !== null) {
    clearTimeout(dictation_error_timer)
    dictation_error_timer = null
  }
  if (!message) return
  dictation_error_timer = setTimeout(() => {
    dictation_error_timer = null
    dictation_error.value = ''
  }, 3000)
})
onScopeDispose(() => {
  if (dictation_error_timer !== null) clearTimeout(dictation_error_timer)
})

/** 麦克风键文案（听写中要能看出「再点一下是停止」） */
const mic_label = computed(() => {
  if (dictation_phase.value === 'recording') return '停止听写'
  if (dictation_phase.value === 'uploading') return '正在完成识别…'
  return '听写（右键打开语音页）'
})

/**
 * 听写灰字区：展示真实流式 partial；还没有识别文本时显示状态提示。
 * 只读预览，绝不写进 text.value（用户草稿始终保留）。
 */
const dictation_ghost = computed(() => {
  if (dictation_phase.value === 'recording') {
    return dictation_partial.value || '正在听写…'
  }
  if (dictation_phase.value === 'uploading') {
    return dictation_partial.value ? `正在完成识别… ${dictation_partial.value}` : '正在完成识别…'
  }
  return ''
})
const mic_title = '听写：点一下开始，再点一下结束并转写；右键打开语音页'

/** 听写结果入口：组合期一律排队，结束后再插（中文输入法不能被写穿） */
function insert_dictated(raw: string): void {
  const piece = raw.replace(/\s+$/, '')
  if (!piece.trim()) return
  if (is_composing.value) {
    pending_dictation = pending_dictation ? `${pending_dictation}${piece}` : piece
    return
  }
  apply_dictation(piece)
}

/**
 * 写进输入框：有选区替换选区，无选区插光标处（与粘贴一致）。
 * 用 text.value 整体赋回 + setSelectionRange 定位光标；不发送、不跳页、不清草稿。
 */
function apply_dictation(piece: string): void {
  const el = textarea_ref.value
  const current = text.value
  const start = el?.selectionStart ?? current.length
  const end = el?.selectionEnd ?? start
  text.value = `${current.slice(0, start)}${piece}${current.slice(end)}`
  const caret = start + piece.length
  void nextTick(() => {
    const box = textarea_ref.value
    // 只恢复光标，不抢焦点：焦点是否在输入框由按钮的 mousedown.prevent 保证
    box?.setSelectionRange(caret, caret)
    auto_resize()
  })
}

/** compositionstart：进入组合期，期间禁止写 text.value */
function on_composition_start(): void {
  is_composing.value = true
}

/** compositionend：先走既有 IME 回车守卫，再把组合期暂存的听写文本落地 */
function on_composition_end(): void {
  ime.on_composition_end()
  is_composing.value = false
  if (!pending_dictation) return
  const piece = pending_dictation
  pending_dictation = ''
  apply_dictation(piece)
}

/** 麦克风左键：开始 / 结束听写（识别中直接忽略，避免重复请求） */
function open_voice(): void {
  if (dictation_phase.value === 'recording') {
    void stop_dictation()
    return
  }
  if (dictation_phase.value === 'uploading') return
  void start_dictation()
}

/** 语音页入口保留（右键 / 关闭听写时仍可用），不删旧能力 */
function open_voice_page(): void {
  void router.push('/voice')
}

/* ------------------------- 输入框自适应高度（≤200px） ------------------------ */

/** 输入区 textarea 引用（用于按内容测量高度） */
const textarea_ref = ref<HTMLTextAreaElement | null>(null)

/** 输入面上限：clone `max-h-[200px]` */
const MAX_HEIGHT_PX = 200

/**
 * 按内容重算 textarea 高度，并在行数变化时触发轻微弹动过渡。
 * 关键点：先把 height 置 auto 才能拿到真实 scrollHeight（否则只会越撑越大）。
 * 用 FLIP 思路：先关过渡测量目标高度，再回到旧高度强制 reflow，最后恢复 CSS 过渡并设新高度。
 */
function auto_resize(animate = true): void {
  const el = textarea_ref.value
  if (!el) return
  const prev_height = el.getBoundingClientRect().height
  el.style.transition = 'none'
  el.style.height = 'auto'
  const next = Math.min(el.scrollHeight, MAX_HEIGHT_PX)
  el.style.overflowY = el.scrollHeight > MAX_HEIGHT_PX ? 'auto' : 'hidden'
  if (!animate || !prev_height || Math.abs(prev_height - next) < 0.5) {
    el.style.height = `${next}px`
    el.style.transition = ''
    return
  }
  el.style.height = `${prev_height}px`
  // 强制在旧高度落一帧，确保下一次设为新高度时 CSS transition 能生效
  void el.offsetHeight
  el.style.transition = ''
  el.style.height = `${next}px`
}

/* ------------------------------ 草稿持久化 ------------------------------ */
/** 切任务 / 刷新后不丢的草稿（真实 localStorage，不是假数据） */
const DRAFT_KEY = 'verbot.composer.draft'

watch(text, (value) => {
  try {
    if (value) localStorage.setItem(DRAFT_KEY, value)
    else localStorage.removeItem(DRAFT_KEY)
  } catch {
    // 隐私模式下 localStorage 不可写：仅失去持久化，不影响输入
  }
  void nextTick(() => auto_resize())
})

onMounted(() => {
  try {
    const draft = localStorage.getItem(DRAFT_KEY)
    if (draft && !text.value) {
      text.value = draft
    }
  } catch {
    // 读不到草稿时照常从空开始
  }
  void nextTick(() => auto_resize(false))
})
</script>

<template>
  <div
    class="composer"
    :class="{ 'is-dragging': is_dragging }"
    @paste="on_paste"
    @dragenter="on_drag_enter"
    @dragover="on_drag_over"
    @dragleave="on_drag_leave"
    @drop="on_drop"
  >
    <div
      class="composer__box"
      :class="{ 'is-dictating': dictation_phase === 'recording', 'is-sending': submitting }"
    >
      <div v-if="is_dragging" class="composer__drop" aria-hidden="true">
        <span class="composer__drop-text">松开以上传附件</span>
      </div>
      <!-- 录音声波：仅在真实录音时出现，电平来自 useDictation 的真实麦克风 -->
      <VoiceComposerGlow
        v-if="dictation_phase === 'recording'"
        :level="dictation_level_getter"
        :active="true"
        :border-radius="20"
      />

      <!-- 内联菜单：/ 斜杠命令 与 @ 上下文引用（挂在输入框上方，不遮内容） -->
      <Transition name="cmenu">
        <div
          v-if="menu_kind !== 'none'"
          :id="active_menu_list_id"
          class="cmenu"
          role="listbox"
          :aria-label="menu_kind === 'slash' ? '斜杠命令' : '引用上下文'"
        >
          <div class="cmenu__head">
            <span class="cmenu__kind">{{ menu_kind === 'slash' ? '命令' : '引用' }}</span>
            <span class="cmenu__hint">
              {{ menu_kind === 'at' && at_loading ? '读取中…' : `${menu_items.length} 项` }}
            </span>
          </div>
          <button
            v-for="(item, i) in menu_items"
            :key="item.key"
            :id="menu_option_id(i)"
            type="button"
            class="cmenu__row"
            :class="{ 'is-active': i === menu_index }"
            role="option"
            :aria-selected="i === menu_index"
            @mouseenter="menu_index = i"
            @mousedown.prevent="menu_index = i; accept_menu()"
          >
            <span class="cmenu__badge">{{ item.badge }}</span>
            <span class="cmenu__label">{{ item.label }}</span>
            <span class="cmenu__meta">{{ item.meta }}</span>
          </button>
          <div v-if="!menu_items.length" class="cmenu__empty">
            {{ menu_kind === 'at' ? '没有可引用的产出或技能' : '没有匹配的命令' }}
          </div>
        </div>
      </Transition>

      <!-- 附件区（工作区入口已隐藏） -->
      <div v-if="attachments.length" class="composer__ctx">
        <span v-for="(a, i) in attachments" :key="`${a.type}-${i}`" class="ctx-chip" :title="attachment_label(a)">
          <span class="ctx-chip__key">{{ attach_type_label(a.type) }}</span>
          <span class="ctx-chip__val ctx-chip__val--static"><FileName :name="attachment_label(a)" /></span>
          <button type="button" class="ctx-chip__x" aria-label="移除附件" @click="remove_attachment(i)">×</button>
        </span>
      </div>

      <textarea
        ref="textarea_ref"
        v-model="text"
        rows="1"
        placeholder="描述你想完成的工作…"
        role="combobox"
        aria-label="输入任务"
        aria-autocomplete="list"
        aria-haspopup="listbox"
        :aria-expanded="menu_kind !== 'none'"
        :aria-controls="menu_kind !== 'none' ? active_menu_list_id : undefined"
        :aria-activedescendant="
          menu_kind !== 'none' && menu_items.length ? menu_option_id(menu_index) : undefined
        "
        @input="detect_trigger"
        @keydown="on_keydown"
        @compositionstart="on_composition_start"
        @compositionend="on_composition_end"
        @click="detect_trigger"
        @blur="close_menu"
      />

      <!-- 听写灰字：只渲染真实 partial / 状态提示 / 错误，绝不写进 text.value -->
      <p v-if="dictation_ghost" class="composer__ghost" aria-hidden="true">{{ dictation_ghost }}</p>
      <p v-else-if="dictation_error" class="composer__ghost is-error" role="status">{{ dictation_error }}</p>

      <div class="composer__bar">
        <div class="composer__left">
          <!-- ＋ 菜单：附件 / 文件 / 产物 / 命令 / 插件 / 技能 -->
          <div class="plus-wrap">
            <button
              ref="plus_btn"
              type="button"
              class="icon-btn"
              :disabled="uploading"
              aria-label="添加内容"
              aria-haspopup="menu"
              :aria-expanded="plus_open"
              :title="uploading ? '上传中…' : '添加内容'"
              data-composer-plus-trigger
              @click="toggle_plus"
            >
              <svg v-if="!uploading" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
                <path d="M12 5v14M5 12h14" />
              </svg>
              <span v-else class="icon-btn__spinner" aria-hidden="true" />
            </button>
            <ComposerPlusMenu
              v-model:open="plus_open"
              :anchor_left="plus_anchor.left"
              :anchor_bottom="plus_anchor.bottom"
              :task_id="props.task_id"
              :workspace_path="workspace_path"
              @pick-files="on_plus_pick_files"
              @attach="on_plus_attach"
              @command="on_plus_command"
              @navigate="on_plus_navigate"
            />
          </div>

          <!-- 执行 Agent（真实：GET /agents；与模型同款弧形选择器） -->
          <ArcSelect
            class="agent-pick"
            :model-value="agent_id != null ? String(agent_id) : ''"
            :options="agent_arc_options"
            :label="current_agent_name"
            aria_label="执行 Agent"
            :title="locked_agent ? '会话执行 Agent 已锁定（换 Agent 请新建会话）' : '执行 Agent（真实：Agent 列表）'"
            :disabled="locked_agent"
            @change="on_agent_pick"
          />

          <!-- 模型：切换只作用当前 Agent，下一轮任务生效 -->
          <!-- 模型 + 思考强度：悬停展开；切换只作用当前 Agent，下一轮任务生效 -->
          <div
            class="model-picker"
            :class="{ 'is-locked': model_disabled }"
            @mouseenter="schedule_open"
            @mouseleave="schedule_close"
            @click.stop
          >
            <button
              type="button"
              class="model-picker__btn"
              :disabled="model_disabled"
              :title="model_title"
              :aria-expanded="model_menu_open"
              @click.stop="toggle_menu"
            >
              <span class="model-picker__name">
                {{ current_model?.display_name ?? model_placeholder }}
              </span>
              <span v-if="current_level_label" class="model-picker__level">
                {{ current_level_label }}
              </span>
              <svg class="model-picker__chevron" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
                <path d="m6 9 6 6 6-6" />
              </svg>
            </button>

            <div v-if="model_menu_open" class="model-pop" @click.stop>
              <div class="model-pop__main">
                <div class="model-pop__info">
                  <div class="model-pop__title">
                    {{ current_model?.display_name ?? '未选择模型' }}
                  </div>
                  <div class="model-pop__code">{{ current_model?.model_name ?? '' }}</div>
                  <div class="model-pop__meta">
                    上下文 {{ format_context(current_model?.context_window) }}
                  </div>

                  <div class="model-pop__think">
                    <div class="model-pop__think-head">
                      <span>思考强度</span>
                      <button
                        v-if="props.thinking_level"
                        type="button"
                        class="model-pop__reset"
                        :disabled="thinking_busy"
                        @click="pick_level(null)"
                      >
                        跟随默认
                      </button>
                    </div>
                    <div v-if="current_levels.length" class="model-pop__levels">
                      <ThinkingLevelSliderHost
                        :labels="current_levels.map((level) => level_labels[level] ?? level)"
                        :value="Math.max(0, current_levels.indexOf(effective_level))"
                        @change="on_level_index"
                      />
                    </div>
                    <p v-else class="model-pop__empty">该模型未配置思考档位</p>
                  </div>
                </div>

                <div class="model-pop__list">
                  <ModelArcPickerHost
                    v-if="models.length"
                    :options="arc_options"
                    :value="model_id != null ? String(model_id) : ''"
                    @change="on_arc_change"
                  />
                  <p v-else class="model-pop__empty">还没有可用模型</p>
                  <div class="model-pop__sep" />
                  <button type="button" class="model-pop__manage" @click="go_models">
                    模型管理
                  </button>
                </div>
              </div>
            </div>
          </div>

        </div>

        <div class="composer__right">
          <!-- 🎤 听写：左键开始/结束，右键保留 /voice 语音页入口 -->
          <button
            type="button"
            class="icon-btn"
            :class="{ 'is-recording': dictation_phase === 'recording' }"
            :aria-label="mic_label"
            :title="mic_title"
            @mousedown.prevent
            @click="open_voice"
            @contextmenu.prevent="open_voice_page"
          >
            <span v-if="dictation_phase === 'uploading'" class="icon-btn__spinner" aria-hidden="true" />
            <svg v-else width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
              <rect x="9" y="3" width="6" height="11" rx="3" />
              <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" />
            </svg>
          </button>

          <!-- 主键：有内容=发送（↑） · 无内容=语音 · 执行中=停止（■，双态）；金属环 1:1 -->
          <MetalSendButton
            :mode="send_mode"
            :disabled="send_disabled"
            :label="primary_label"
            @activate="primary_action"
          />
        </div>
      </div>
    </div>

    <!-- 输入框下方常驻：工作区（左）· Plan 只读 / 权限（右） -->
    <div class="composer__meta">
      <div class="composer__ws">
        <template v-if="ws_editing">
          <input
            ref="ws_input"
            v-model="ws_draft"
            class="ws-chip__input"
            type="text"
            placeholder="输入工作区绝对路径…"
            aria-label="工作区路径"
            spellcheck="false"
            @keydown="on_ws_keydown"
            @blur="commit_ws"
          />
        </template>
        <template v-else>
          <button
            type="button"
            class="ws-chip"
            :class="{ 'is-default': !workspace_path, 'is-locked': locked_workspace }"
            :disabled="locked_workspace"
            :title="locked_workspace ? '工作区已随会话锁定' : workspace_path || DEFAULT_WORKSPACE_LABEL"
            @click="pick_workspace"
          >
            <svg
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.8"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
            </svg>
            <span class="ws-chip__label">{{ workspace_chip_text }}</span>
          </button>
          <button
            v-if="!locked_workspace && workspace_path"
            type="button"
            class="ws-chip__edit"
            title="手动输入工作区路径"
            aria-label="手动输入工作区路径"
            @click="start_edit_ws"
          >
            <svg
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.8"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path d="M4 20h4L19 9l-4-4L4 16v4z" />
              <path d="m13.5 6.5 4 4" />
            </svg>
          </button>
        </template>
      </div>

      <div class="composer__meta-right">
        <!-- 任务默认直接执行（goal）；选中 Plan 时提示只读，并可一键切回 -->
        <button
          v-if="mode === 'plan'"
          type="button"
          class="plan-chip"
          title="Plan 模式：只读调研 + 计划 + 提问，不执行写操作；点击切回直接执行"
          @click="mode = 'goal'"
        >
          <span class="plan-chip__dot" aria-hidden="true" />
          Plan 只读
          <span class="plan-chip__x" aria-hidden="true">×</span>
        </button>

        <!-- 权限模式：评审图格式菜单；运行中只读展示当前任务实际权限 -->
        <PermissionMenu
          :model-value="permission_menu_value"
          :locked="permission_locked"
          :unknown="permission_unknown"
          @select="on_permission_pick"
        />
      </div>
    </div>

    <!-- 上下文预算：低频设置，默认折叠，按需展开（Agent 级，下一轮任务生效） -->
    <details class="composer__adv">
      <summary class="composer__adv-toggle">上下文设置</summary>
      <ContextBudgetSlider
        v-model="max_context_tokens"
        :max-tokens="context_window"
        :disabled="agent_id == null"
        :saving="context_saving"
        @change="emit('context-change', $event)"
      />
    </details>

    <!-- 会话上下文压缩（手动）：任务运行中由自动压缩接管，按钮禁用 -->
    <div v-if="session_id" class="composer__compact">
      <button
        type="button"
        class="composer__compact-btn"
        :disabled="compact_disabled || compact_busy"
        :title="compact_hint || '把更早的对话压成结构化摘要，后续轮次上下文更小'"
        @click="emit('compact-context')"
      >
        {{ compact_busy ? '压缩中…' : '压缩上下文' }}
      </button>
      <span v-if="compact_hint" class="composer__compact-hint">{{ compact_hint }}</span>
    </div>

    <!-- 脚注：真实提示（不是装饰文案）；空态补快捷键，会话态只留当前语义 -->
    <p class="composer__foot">
      {{ foot_lead }}<span v-if="foot_lead" class="composer__foot-note"> · </span><span class="composer__foot-note">{{ permission_note }}</span>
    </p>

    <input
      ref="file_input"
      type="file"
      class="composer__hidden"
      multiple
      tabindex="-1"
      aria-hidden="true"
      @change="on_files_picked"
    />

    <!-- 工作区目录树选择器（数据源 GET /api/v1/files/browse） -->
    <WorkspacePicker
      v-model="picker_open"
      :initial-path="workspace_path"
      @select="on_workspace_picked"
    />
  </div>
</template>

<style scoped>
/*
 * Composer（clone 形态）：
 *   - 26px 圆角输入面，1px 描边，暗色无阴影 / 亮色一层极浅投影；
 *   - 输入 16px / 行高 24 / padding 14 16 4，最高 200px 后内部滚动；
 *   - 底部一行工具条：左（附件 / 工作区 / Agent / 模式），右（语音 / 圆形主键）。
 * 令牌一律带兜底：01 的 --radius-composer / --radius-pill / --composer-shadow 合并前不存在。
 */
.composer {
  width: 100%;
}

.composer__box {
  position: relative;
  /* 自成层叠上下文：录音/发送光效层用 z-index:-1 压在底色之上、内容之下 */
  isolation: isolate;
  /* 语音光效取色（视觉参考 LeiBox voice-glow）：全部由主题状态令牌混出，双主题自动适配 */
  --voice-a: var(--st-done, #5b9bff);
  --voice-b: var(--st-running, #2fd08a);
  --voice-c: color-mix(in srgb, var(--st-done, #5b9bff) 58%, var(--st-idle, #667c8d));
  /* 层次：输入面比页面高一档，再从顶部扫一层 3% 的极浅高光 —— 有层次但不是玻璃 */
  background:
    linear-gradient(180deg, color-mix(in srgb, var(--text) 3%, transparent) 0%, transparent 42%),
    var(--surface-3, #303030);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-composer, 26px);
  box-shadow: var(--composer-shadow, none);
  transition:
    border-color 160ms ease,
    box-shadow 160ms ease,
    outline-color 160ms ease,
    transform 160ms ease;
}
.composer__box:hover {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.16));
}
/* 聚焦：beUI 青作为「AI 输入态」唯一强调色 + 1px 抬升；只做视觉，不动高度与自适应 */
.composer__box:focus-within {
  border-color: color-mix(in srgb, var(--vb-cyan) 42%, var(--border));
  outline: 3px solid color-mix(in srgb, var(--vb-cyan) 16%, transparent);
  outline-offset: 1px;
  box-shadow: var(--shadow-sm, 0 1px 2px rgba(0, 0, 0, 0.2));
  transform: translateY(-1px);
}

/* ==========================================================================
 * 录音 / 发送光效（视觉参考 LeiBox voice-glow 的「光从边缘升起」概念，纯 CSS）
 * --------------------------------------------------------------------------
 * 原则：
 *   - 只画在输入面底色之上、文字之下（z-index:-1 + isolation），不压字、不遮控件；
 *   - 全部 pointer-events:none，零布局参与（不改 textarea 高度、IME、附件、权限、听写）；
 *   - 低饱和、小面积：暗色用 8%–20% 混色，亮色随主题令牌自然压深；
 *   - 录音呼吸做长周期（2.8s+），发送只跑一次（≤700ms），不持续闪烁。
 * ========================================================================== */

.composer__glow,
.composer__sweep {
  position: absolute;
  inset: -1px;
  z-index: -1;
  border-radius: calc(var(--radius-composer, 26px) + 1px);
  pointer-events: none;
  /* 兜底：任何意外溢出都不产生可交互区域 */
  overflow: hidden;
}

/* 录音：底部两角升起蓝 / 绿柔光，中段带一层极淡的蓝紫过渡 */
.composer__glow {
  opacity: 0;
  background:
    radial-gradient(
      88% 120% at 10% 124%,
      color-mix(in srgb, var(--voice-a) 20%, transparent) 0%,
      transparent 64%
    ),
    radial-gradient(
      84% 118% at 92% 126%,
      color-mix(in srgb, var(--voice-b) 16%, transparent) 0%,
      transparent 62%
    ),
    radial-gradient(
      120% 92% at 50% 118%,
      color-mix(in srgb, var(--voice-c) 12%, transparent) 0%,
      transparent 58%
    );
  transition: opacity 320ms ease;
}
/* 底缘一道流动的细光：录音时轻微横向流动（4.2s，慢且低透明） */
.composer__glow::after {
  content: '';
  position: absolute;
  left: 18px;
  right: 18px;
  bottom: 1px;
  height: 2px;
  border-radius: 2px;
  background: linear-gradient(
    90deg,
    transparent 0%,
    color-mix(in srgb, var(--voice-a) 70%, transparent) 30%,
    color-mix(in srgb, var(--voice-b) 70%, transparent) 55%,
    color-mix(in srgb, var(--voice-c) 60%, transparent) 72%,
    transparent 100%
  );
  background-size: 220% 100%;
  filter: blur(1.5px);
  opacity: 0;
  transition: opacity 320ms ease;
}

.composer__box.is-dictating .composer__glow {
  opacity: 1;
  animation: composer-voice-breathe 3.2s ease-in-out infinite;
}
.composer__box.is-dictating .composer__glow::after {
  opacity: 0.55;
  animation: composer-voice-flow 4.2s linear infinite;
}
/* 录音描边：极轻的状态色描边 + 一圈贴边微光；不改 outline（focus ring 仍归 focus-within） */
.composer__box.is-dictating {
  border-color: color-mix(in srgb, var(--voice-a) 36%, var(--border, rgba(255, 255, 255, 0.1)));
  box-shadow:
    0 0 0 1px color-mix(in srgb, var(--voice-a) 16%, transparent),
    0 6px 22px -16px color-mix(in srgb, var(--voice-a) 55%, transparent),
    0 12px 34px -26px color-mix(in srgb, var(--voice-b) 50%, transparent);
}
/* 录音时主键同步轻微 pulse（停止键不参与，语义与配色都归状态色） */
.composer__box.is-dictating .primary-btn:not(.is-stop) {
  animation: composer-voice-pulse 1.8s ease-in-out infinite;
}

@keyframes composer-voice-breathe {
  0%,
  100% {
    opacity: 0.62;
  }
  50% {
    opacity: 1;
  }
}
@keyframes composer-voice-flow {
  from {
    background-position: 0% 0;
  }
  to {
    background-position: 220% 0;
  }
}
@keyframes composer-voice-pulse {
  0%,
  100% {
    box-shadow: 0 0 0 0 color-mix(in srgb, var(--voice-a) 26%, transparent);
  }
  50% {
    box-shadow: 0 0 0 4px color-mix(in srgb, var(--voice-a) 10%, transparent);
  }
}

/* 发送：一次短促扫光（由左向右掠过输入面，640ms 跑一次即止） */
.composer__sweep {
  opacity: 0;
  background: linear-gradient(
    104deg,
    transparent 32%,
    color-mix(in srgb, var(--vb-cyan) 22%, transparent) 50%,
    transparent 68%
  );
  background-size: 240% 100%;
  background-position: 130% 0;
}
.composer__box.is-sending .composer__sweep {
  animation: composer-send-sweep 640ms cubic-bezier(0.4, 0, 0.2, 1) 1 both;
}
/* 发送描边：与聚焦态同一枚青色（不抢录音的状态语义） */
.composer__box.is-sending {
  border-color: color-mix(in srgb, var(--vb-cyan) 36%, var(--border));
}
/* 主键同步一次外扩光环，与扫光同时结束 */
/* 拖拽文件到聊天框：覆盖提示层（不拦截鼠标事件） */
.composer__drop {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1.5px dashed color-mix(in srgb, var(--vb-cyan) 70%, var(--text));
  border-radius: inherit;
  background: color-mix(in srgb, var(--vb-cyan) 12%, var(--surface-3, #303030));
  pointer-events: none;
}
.composer__drop-text {
  font-size: 13px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.composer__box.is-sending .primary-btn:not(.is-stop) {
  animation: composer-send-ring 640ms ease-out 1;
}

@keyframes composer-send-sweep {
  0% {
    opacity: 0;
    background-position: 130% 0;
  }
  18% {
    opacity: 1;
  }
  100% {
    opacity: 0;
    background-position: -130% 0;
  }
}
@keyframes composer-send-ring {
  0% {
    box-shadow: 0 0 0 0 color-mix(in srgb, var(--vb-cyan) 34%, transparent);
  }
  100% {
    box-shadow: 0 0 0 9px transparent;
  }
}

.composer__ctx {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 14px 0;
}

/* 上下文 chip：小胶囊，13px */
.ctx-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 260px;
  height: 26px;
  padding: 0 8px 0 10px;
  border: 1px solid var(--border, rgba(0, 0, 0, 0.08));
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-2, #2b2b2b);
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.ctx-chip--edit {
  padding: 0 10px;
  border-color: color-mix(in srgb, var(--vb-cyan) 45%, var(--border));
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--vb-cyan) 16%, transparent);
}
.ctx-chip__key {
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.ctx-chip__val {
  min-width: 0;
  max-width: 180px;
  padding: 0;
  border: none;
  background: transparent;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font: inherit;
  font-size: 12px;
  color: var(--text, #ececec);
  cursor: pointer;
}
.ctx-chip__val--static {
  cursor: default;
}
/* 默认工作区 chip：虚线描边 + 次要字色，视觉上明确「还没选，发出去才建」 */
.ctx-chip--default {
  border-style: dashed;
}
.ctx-chip--default .ctx-chip__val {
  max-width: 220px;
}
.ctx-chip__val--muted {
  color: var(--text-3, #9b9b9b);
}
.ctx-chip__val:hover {
  color: var(--vb-cyan);
}
.ctx-chip__x {
  flex: none;
  width: 16px;
  height: 16px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: var(--text-3, #9b9b9b);
  font: inherit;
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
}
.ctx-chip__x:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.ctx-chip__input {
  width: 200px;
  padding: 0;
  border: none;
  background: transparent;
  font: inherit;
  font-size: 12px;
  color: var(--text, #ececec);
}
.ctx-chip__input:focus {
  outline: none;
}

/* 输入区：16px / 行高 24 / 6 14 2（单行初始高度，约 32px） */
.composer__box textarea {
  display: block;
  width: 100%;
  min-height: 24px;
  max-height: 200px;
  padding: 6px 14px 2px;
  border: none;
  background: transparent;
  resize: none;
  overflow-y: hidden;
  font-family: inherit;
  font-size: 16px;
  line-height: 24px;
  color: var(--text, #ececec);
  caret-color: var(--vb-cyan);
  /* 行数增减时的轻微弹动（JS 用 FLIP 保留旧高度再切新高度） */
  transition: height 220ms cubic-bezier(0.34, 1.45, 0.64, 1);
  will-change: height;
}
.composer__box textarea::placeholder {
  color: var(--text-3, #9b9b9b);
  opacity: 0.9;
}
.composer__box textarea:focus {
  outline: none;
  box-shadow: none;
}

/* 底部工具条：一行，左右分组（左=上下文，右=动作） */
.composer__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 2px 8px 6px 10px;
  flex-wrap: wrap;
}
.composer__left,
.composer__right {
  display: flex;
  align-items: center;
  gap: 2px;
  min-width: 0;
}
.composer__left {
  flex: 1 1 auto;
  flex-wrap: wrap;
  row-gap: 4px;
}
.composer__right {
  flex: none;
  gap: 4px;
  margin-left: auto;
  padding-left: 10px;
}
/* 动作组与上下文组之间的发丝分隔：分组一眼可见（窄屏换行时收起） */
.composer__right::before {
  content: '';
  flex: none;
  width: 1px;
  height: 18px;
  margin-right: 4px;
  border-radius: 1px;
  background: var(--border, rgba(255, 255, 255, 0.1));
}
.tool-btn {
  flex: none;
  white-space: nowrap;
}
/* 上下文组（工作区 / Agent）与行为组（模式 / 权限）之间留 4px 断点 */
.agent-pick,
.perm-pick {
  margin-left: 2px;
}
/* 模型选择 + 思考强度面板（悬停展开） */
.model-picker {
  position: relative;
  flex: none;
  margin-left: 0;
}
.model-picker.is-locked {
  opacity: 0.62;
}
.model-picker__btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 10px 0 12px;
  border: none;
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  color: var(--text-2, #b4b4b4);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
  max-width: 220px;
}
.model-picker__btn:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}
.model-picker__btn:disabled {
  cursor: not-allowed;
}
.model-picker__name {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  max-width: 140px;
}
.model-picker__level {
  flex: none;
  padding: 1px 6px;
  border-radius: var(--radius-sm);
  background: var(--surface-2, rgba(255, 255, 255, 0.08));
  color: var(--text-3, #9b9b9b);
  font-size: 11px;
}
.model-picker__chevron {
  flex: none;
}
.model-pop {
  position: absolute;
  left: 0;
  bottom: calc(100% + 8px);
  z-index: 120;
  width: 560px;
  max-width: min(560px, calc(100vw - 24px));
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-lg);
  overflow: hidden;
}
.model-pop__main {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 232px;
}
.model-pop__info {
  padding: var(--sp-3) var(--sp-4);
}
.model-pop__title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text, #ececec);
}
.model-pop__code {
  margin-top: 2px;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}
.model-pop__meta {
  margin-top: 8px;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.model-pop__think {
  margin-top: var(--sp-3);
  padding-top: var(--sp-3);
  border-top: 1px solid var(--border);
}
.model-pop__think-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.model-pop__levels {
  display: block;
  margin-top: 10px;
}
.model-pop__level {
  flex: 1;
  height: 28px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-2, #b4b4b4);
  font-size: 12px;
  cursor: pointer;
}
.model-pop__level:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
}
.model-pop__level.is-on {
  border-color: color-mix(in srgb, var(--vb-cyan) 48%, transparent);
  color: var(--vb-cyan);
  background: var(--vb-cyan-tint);
  box-shadow: inset 0 -2px 0 var(--vb-cyan);
}
.model-pop__empty {
  margin: 8px 0 0;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}
.model-pop__reset {
  border: none;
  background: transparent;
  color: var(--text-3, #9b9b9b);
  font-size: 11px;
  cursor: pointer;
}
.model-pop__list {
  border-left: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  padding: 6px;
  max-height: 300px;
  overflow: auto;
}
.model-pop__item {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: var(--sp-2) 10px;
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-2);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}
.model-pop__item:hover {
  background: var(--surface-hover);
}
.model-pop__item.is-on {
  background: var(--vb-cyan-tint);
  color: var(--text, #ececec);
}
.model-pop__item-meta {
  color: var(--text-3, #9b9b9b);
  font-size: 11px;
}
.model-pop__sep {
  height: 1px;
  margin: 6px 4px;
  background: var(--border, rgba(255, 255, 255, 0.1));
}
.model-pop__manage {
  width: 100%;
  padding: var(--sp-2) 10px;
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-2);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}
.model-pop__manage:hover {
  background: var(--surface-hover);
}

/* ＋ 与它的菜单：菜单 Teleport 到 body，这里只负责按钮布局 */
.plus-wrap {
  display: inline-flex;
  flex: none;
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex: none;
  padding: 0;
  border: none;
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  color: var(--text, #ececec);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.icon-btn:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.icon-btn:active:not(:disabled) {
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
}
.icon-btn:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}
.icon-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
/* 听写中：麦克风变红并呼吸，点一下即「停止并转写」 */
.icon-btn.is-recording {
  color: var(--st-error, #ff5a47);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.16));
  animation: composer-pulse 1.4s ease-in-out infinite;
}
@keyframes composer-pulse {
  0%,
  100% {
    box-shadow: 0 0 0 0 rgba(255, 90, 71, 0.4);
  }
  50% {
    box-shadow: 0 0 0 6px rgba(255, 90, 71, 0);
  }
}

/* 听写灰字 / 错误提示：贴在输入框下方，不占输入区、可点击穿透 */
.composer__ghost {
  margin: 0;
  padding: 0 16px 6px;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-3, #9b9b9b);
  white-space: pre-wrap;
  word-break: break-word;
  pointer-events: none;
}
.composer__ghost.is-error {
  color: var(--st-error, #ff5a47);
  pointer-events: auto;
}
.icon-btn__spinner {
  width: 14px;
  height: 14px;
  border: 2px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-top-color: var(--text-2, #b4b4b4);
  border-radius: 50%;
  animation: composer-spin 0.9s linear infinite;
}

.tool-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 10px;
  border: none;
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  font-weight: 500;
  color: var(--text, #ececec);
  cursor: pointer;
  transition: background 120ms ease;
}
.tool-btn:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}
.tool-btn:active:not(:disabled) {
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
}
.tool-btn:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}
.tool-btn.has-value {
  background: var(--vb-cyan-tint);
  color: var(--text, #ececec);
}
/* 会话锁定的上下文：可读但不可改（不做「假禁用」，靠 cursor + 降透明度表达） */
.tool-btn:disabled,
.tool-btn.is-locked {
  opacity: 0.62;
  cursor: default;
}
.tool-btn:disabled:hover,
.tool-btn.is-locked:hover {
  background: transparent;
}
.tool-btn.is-locked.has-value:hover {
  background: var(--vb-cyan-tint);
}
.tool-btn__dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--st-running, #2fd08a);
}

/* Agent / 权限选择：外观与交互统一由 ArcSelect（弧形选择器）承担 */
/* Plan 模式提示：只读调研 + 计划 + 提问；点击切回默认执行 */
.plan-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 10px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-2);
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  white-space: nowrap;
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.plan-chip:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.plan-chip__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--st-waiting);
}
.plan-chip__x {
  color: var(--text-4);
}
/* 圆形主键 32px：实底 --accent（hover 提亮 + ring，active 收一下，反馈明确） */
.primary-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  padding: 0;
  border: none;
  border-radius: var(--radius-pill, 999px);
  background: var(--accent, #ececec);
  color: var(--accent-contrast, #0d0d0d);
  cursor: pointer;
  transition:
    background 120ms ease,
    box-shadow 140ms ease,
    transform 120ms ease,
    opacity 120ms ease;
}
.primary-btn:hover:not(:disabled):not(.is-stop) {
  background: var(--accent-hover, #ffffff);
  box-shadow: 0 0 0 3px var(--accent-tint, rgba(255, 255, 255, 0.1));
  transform: translateY(-1px);
}
.primary-btn:active:not(:disabled) {
  transform: translateY(0) scale(0.96);
  box-shadow: none;
}
.primary-btn:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 2px;
}
.primary-btn:disabled,
.primary-btn.is-disabled,
.primary-btn.is-blocked {
  opacity: 0.4;
  cursor: not-allowed;
}
.primary-btn.is-stop {
  background: var(--st-error, #ff5a47);
  color: #ffffff;
}
.primary-btn.is-stop:hover:not(:disabled) {
  background: color-mix(in srgb, var(--st-error, #ff5a47) 86%, #000000);
  box-shadow: 0 0 0 3px var(--st-error-tint, rgba(255, 90, 71, 0.16));
}
.primary-btn.is-pending {
  animation: composer-pulse 1.4s ease-in-out infinite;
}
.primary-btn__spinner {
  width: 14px;
  height: 14px;
  border: 2px solid color-mix(in srgb, currentColor 30%, transparent);
  border-top-color: currentColor;
  border-radius: 50%;
  animation: composer-spin 0.9s linear infinite;
}
@keyframes composer-spin {
  to {
    transform: rotate(360deg);
  }
}
@keyframes composer-pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.55;
  }
}

/* 脚注：12px --text-3 */
.composer__foot {
  margin: 4px 0 0;
  padding: 0 6px;
  font-size: 12px;
  line-height: 1.2;
  color: var(--text-3, #9b9b9b);
  text-align: center;
}
.composer__foot-note {
  color: var(--text-3, #9b9b9b);
  opacity: 0.85;
}

.composer__hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

/* ---------- 内联菜单（/ 与 @）：浮层卡片 ---------- */
.cmenu {
  position: absolute;
  left: 8px;
  right: 8px;
  bottom: calc(100% + 8px);
  z-index: 30;
  max-height: 280px;
  overflow-y: auto;
  padding: 4px;
  background: var(--surface-elevated, #303030);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
  box-shadow: var(--shadow-lg, 0 8px 24px rgba(0, 0, 0, 0.35));
}
.cmenu__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 8px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.cmenu__kind {
  font-weight: 500;
}
.cmenu__hint {
  color: var(--text-3, #9b9b9b);
}
.cmenu__row {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 7px 8px;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  text-align: left;
  font-family: inherit;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}
.cmenu__row.is-active {
  background: var(--vb-cyan-tint);
  color: var(--text, #ececec);
}
.cmenu__badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 18px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  font-size: 12px;
  font-weight: 600;
  color: var(--text-3, #9b9b9b);
}
.cmenu__label {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
}
.cmenu__meta {
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  white-space: nowrap;
}
.cmenu__empty {
  padding: 10px 8px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.cmenu-enter-active,
.cmenu-leave-active {
  transition: opacity 140ms ease, transform 140ms ease;
}
.cmenu-enter-from,
.cmenu-leave-to {
  opacity: 0;
  transform: translateY(4px);
}

@media (prefers-reduced-motion: reduce) {
  .cmenu-enter-active,
  .cmenu-leave-active,
  .primary-btn.is-pending,
  .icon-btn__spinner,
  .primary-btn__spinner,
  .icon-btn.is-recording,
  .composer__box textarea {
    animation: none;
    transition: none;
  }
  /* 光效降级：停掉呼吸 / 流动 / 扫光，只保留一层静态微光（状态仍可辨） */
  .composer__box.is-dictating .composer__glow {
    animation: none;
    opacity: 0.55;
  }
  .composer__box.is-dictating .composer__glow::after {
    animation: none;
    opacity: 0.35;
  }
  .composer__box.is-dictating .primary-btn:not(.is-stop),
  .composer__box.is-sending .primary-btn:not(.is-stop),
  .composer__box.is-sending .composer__sweep {
    animation: none;
  }
  .composer__box.is-sending .composer__sweep {
    opacity: 0;
  }
  .composer__glow {
    transition: none;
  }
  .composer__box,
  .icon-btn,
  .tool-btn,
  .primary-btn {
    transition: none;
  }
  .composer__box:focus-within,
  .primary-btn:hover:not(:disabled),
  .primary-btn:active:not(:disabled) {
    transform: none;
  }
}

@media (max-width: 640px) {
  /* 底部贴上安全区（刘海屏 / 手势条）：不把输入面压进系统手势带 */
  .composer {
    padding-bottom: env(safe-area-inset-bottom, 0px);
  }
  /* 弹层在移动端用 position:fixed 贴视口；focus 的 1px 抬升会生成包含块，这里关掉 */
  .composer__box:focus-within {
    transform: none;
  }
  .composer__bar {
    padding: 2px 6px 6px 8px;
    align-items: flex-end;
  }
  .composer__right {
    padding-left: 0;
  }
  .composer__right::before {
    display: none;
  }
  .tool-btn {
    padding: 0 8px;
  }

  /* 模型弹层：窄屏不再是 560px 双栏浮层，改成贴底的整宽抽屉（单列纵向堆叠） */
  .model-pop {
    position: fixed;
    left: 12px;
    right: 12px;
    top: auto;
    bottom: calc(72px + env(safe-area-inset-bottom, 0px));
    width: auto;
    max-width: none;
    max-height: 60dvh;
    overflow: auto;
    border-radius: 16px;
  }
  .model-pop__main {
    grid-template-columns: 1fr;
  }
  .model-pop__list {
    border-left: none;
    border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
    max-height: none;
    overflow: visible;
  }
}

/* 触屏（窄屏或粗指针）：主键与工具键放到 44px 热区，桌面鼠标尺寸不变 */
@media (max-width: 767px), (pointer: coarse) {
  .icon-btn {
    width: 44px;
    height: 44px;
  }
  .tool-btn {
    height: 44px;
  }
  .model-picker__btn {
    height: 44px;
  }
  /* 主键在 React 岛内部（MetalFx 按宿主尺寸适配画布），故用 :deep 放宽按钮本体 */
  .composer__right :deep(.vb-send),
  .composer__right :deep(.metal-send-fallback) {
    width: 44px;
    height: 44px;
  }
}

/* 会话上下文压缩：与上下文滑杆同一条信息带，弱化为次级操作 */
.composer__compact {
  display: flex;
  align-items: center;
  gap: var(--sp-2, 8px);
  margin-top: var(--sp-1, 4px);
  padding: 0 2px;
}

.composer__compact-btn {
  height: 24px;
  padding: 0 10px;
  border: 0.5px solid color-mix(in srgb, var(--border) 85%, transparent);
  border-radius: var(--radius-full, 999px);
  background: transparent;
  color: var(--text-2);
  font-size: var(--fs-xs, 12px);
  line-height: 1;
  cursor: pointer;
  transition: color 160ms var(--ease-out), background 160ms var(--ease-out);
}

.composer__compact-btn:hover:not(:disabled) {
  background: color-mix(in srgb, var(--accent) 12%, transparent);
  color: var(--text);
}

.composer__compact-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.composer__compact-hint {
  color: var(--text-3, var(--text-2));
  font-size: var(--fs-xs, 12px);
}

/* ==========================================================================
 * v3 产品级设计收敛：输入框 = 页面唯一主要浮层容器
 * 20px 圆角 · 15/24 输入 · 工具条中性化 · 工作区/权限常驻下方 · 低频设置折叠
 * ========================================================================== */
.composer__box {
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-composer, 20px);
  box-shadow: var(--composer-shadow);
  transition:
    border-color 140ms var(--ease-out),
    box-shadow 160ms var(--ease-out);
}
.composer__box:hover {
  border-color: color-mix(in srgb, var(--border-strong) 72%, var(--text-3));
}
.composer__box:focus-within {
  border-color: var(--border-accent);
  outline: none;
  box-shadow:
    var(--composer-shadow),
    0 0 0 3px color-mix(in srgb, var(--brand) 16%, transparent);
  transform: none;
}
.composer__box.is-dictating {
  border-color: color-mix(in srgb, var(--st-error) 42%, var(--border));
  box-shadow: var(--composer-shadow);
}
.composer__box.is-sending {
  border-color: var(--border-accent);
}
.composer__box.is-dictating .primary-btn:not(.is-stop),
.composer__box.is-sending .primary-btn:not(.is-stop) {
  animation: none;
}

/* 输入区：15px / 24px 行高，14 16 4 内边距 */
.composer__box textarea {
  padding: 14px 16px 4px;
  font-size: 15px;
  line-height: 24px;
  caret-color: var(--brand);
  transition: height 160ms var(--ease-out);
  will-change: auto;
}
.composer__box textarea::placeholder {
  color: var(--text-3);
  opacity: 1;
}
.composer__ctx {
  padding: 12px 14px 0;
}

/* 底部工具条：左（＋ / Agent / 模型），右（语音 / 发送） */
.composer__bar {
  padding: 4px 10px 10px;
  flex-wrap: nowrap;
}
.composer__left {
  gap: 2px;
}
.composer__right {
  gap: 6px;
  padding-left: 4px;
}
.composer__right::before {
  content: none;
}

.icon-btn {
  width: 28px;
  height: 28px;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  transition:
    background 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.icon-btn:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}
.icon-btn:active:not(:disabled) {
  background: var(--surface-hover);
}
.icon-btn:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}

.composer__left :deep(.arc-select__btn),
.composer__left .model-picker__btn {
  height: 28px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  font-size: 12.5px;
  transition:
    background 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.composer__left :deep(.arc-select__btn:hover:not(:disabled)),
.composer__left .model-picker__btn:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}
.composer__left :deep(.arc-select__chevron),
.model-picker__chevron {
  color: var(--text-3);
}
.model-picker__level {
  background: var(--surface-2);
  color: var(--text-3);
}

/* 主键：中性反色 32px 圆形，品牌色不铺面 */
.primary-btn {
  width: 32px;
  height: 32px;
  background: var(--accent);
  color: var(--accent-contrast);
}
.primary-btn:hover:not(:disabled):not(.is-stop) {
  background: var(--accent-hover);
  box-shadow: 0 0 0 3px var(--brand-tint);
  transform: none;
}
.primary-btn:active:not(:disabled) {
  transform: scale(0.96);
}
.primary-btn.is-pending {
  animation: none;
}

/* 输入框下方常驻元信息行：工作区（左）· Plan / 权限（右） */
.composer__meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 28px;
  margin-top: 8px;
  padding: 0 4px;
}
.composer__ws {
  display: flex;
  align-items: center;
  gap: 2px;
  min-width: 0;
}
.ws-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: min(320px, 46vw);
  height: 28px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  line-height: 18px;
  cursor: pointer;
  transition:
    background 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.ws-chip:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}
.ws-chip.is-default {
  color: var(--text-3);
}
.ws-chip:disabled {
  cursor: default;
  opacity: 0.72;
}
.ws-chip svg {
  flex: none;
}
.ws-chip__label {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.ws-chip__edit {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-3);
  cursor: pointer;
  transition:
    background 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.ws-chip__edit:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.ws-chip__input {
  width: 260px;
  max-width: 46vw;
  height: 28px;
  padding: 0 8px;
  border: 1px solid var(--border-accent);
  border-radius: var(--radius-sm);
  background: var(--surface);
  color: var(--text);
  font: inherit;
  font-size: 12px;
  outline: none;
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--brand) 14%, transparent);
}
.composer__meta-right {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: none;
}
.composer__meta :deep(.arc-select__btn) {
  height: 28px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  font-size: 12px;
  transition:
    background 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.composer__meta :deep(.arc-select__btn:hover:not(:disabled)) {
  background: var(--surface-hover);
  color: var(--text);
}
.composer__meta :deep(.arc-select__chevron) {
  color: var(--text-3);
}
.composer__meta :deep(.arc-select.is-danger .arc-select__btn) {
  background: var(--st-error-tint);
  color: var(--st-error);
}
.plan-chip {
  height: 28px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--st-waiting);
  font-size: 12px;
  transition: background 120ms var(--ease-out);
}
.plan-chip:hover {
  background: var(--st-waiting-tint);
  color: var(--st-waiting);
}
.plan-chip__x {
  color: var(--text-3);
}

/* 上下文预算：默认折叠成一行弱提示，按需展开 */
.composer__adv {
  margin: 2px 4px 0;
}
.composer__adv-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 4px;
  list-style: none;
  border-radius: var(--radius-xs);
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
  cursor: pointer;
  user-select: none;
}
.composer__adv-toggle::-webkit-details-marker {
  display: none;
}
.composer__adv-toggle::before {
  content: '›';
  display: inline-block;
  font-size: 13px;
  line-height: 1;
  transition: transform 140ms var(--ease-out);
}
.composer__adv[open] .composer__adv-toggle::before {
  transform: rotate(90deg);
}
.composer__adv-toggle:hover {
  color: var(--text-2);
}
.composer__foot {
  margin: 6px 0 0;
  padding: 0 6px;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
}
.composer__compact {
  padding: 0 6px;
}

/* 窄屏 / 触屏：保证 36–44px 热区与元信息行可换行 */
@media (max-width: 640px) {
  .composer__bar {
    flex-wrap: wrap;
  }
  .composer__meta {
    flex-wrap: wrap;
  }
  .ws-chip__input {
    width: 200px;
  }
}
@media (max-width: 767px), (pointer: coarse) {
  .icon-btn {
    width: 40px;
    height: 40px;
  }
  .composer__left :deep(.arc-select__btn),
  .composer__left .model-picker__btn,
  .composer__meta :deep(.arc-select__btn),
  .composer__meta :deep(.perm-trigger),
  .ws-chip,
  .plan-chip {
    height: 40px;
  }
}
</style>

<script setup lang="ts">
/**
 * 本文件用途：工作台底部输入条（Composer）—— Ctrl+Enter 发送、模式切换、工作区/附件 chips。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（TaskCreateRequest：agent_id/input_text/command_mode/workspace_path/attachments；
 *     Attachment：type=file 携带 path，type=skill/output 携带 id）
 *   - contracts/ws/events.md（提交后由实时事件填充会话）
 * 参考实现：fronted_example/src/views/WorkbenchView.vue 的 composer（布局与视觉权威）
 * 真实性约束：
 *   - 发送即调用真实接口（父级决定：等待输入任务走 POST /tasks/{id}/input，否则走 POST /tasks 创建任务）；
 *   - 工作区为「用户主动选择后填入」的上下文，随 POST /tasks 的 workspace_path 提交，不本地造数；
 *   - 附件由「+ 添加文件」经 POST /api/v1/files/upload 真实上传，落盘后以服务端绝对路径
 *     按 Attachment{type:'file', path} 提交（file_name 仅用于 chip 展示）。
 * 已知限制（浏览器安全模型）：
 *   - 网页端无法获取所选文件夹的真实绝对路径：故「选择工作区」改为弹出自研目录树
 *     （`WorkspacePicker`，数据源 `GET /api/v1/files/browse`，由后端列本机目录），
 *     点选后直接得到绝对路径；chip 仍支持点击手动编辑。
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import type { Attachment } from '@/api/task'
import { uploadFile } from '@/api/file'
import { listSkills } from '@/api/agent'
import { listOutputs } from '@/api/resource'
import WorkspacePicker from '@/components/WorkspacePicker.vue'

defineProps<{
  /** 可选执行 Agent（真实：GET /api/v1/agents） */
  agents: { id: number; name: string }[]
  /** 是否禁用发送 */
  disabled?: boolean
  /** 提交中 */
  submitting?: boolean
  /** 提交语义提示（由父级按场景给出） */
  hint: string
  /** 提交按钮文案 */
  submit_label?: string
  /**
   * 当前任务是否正在执行（可停止）。
   * 产品原则「可干预」要求停止按钮在手指可及处 —— 看着 Agent 跑的时候，
   * 不该让人回到列表里去找停止。
   */
  can_stop?: boolean
  /** 停止中 */
  stopping?: boolean
}>()

const emit = defineEmits<{ submit: [text: string]; stop: [] }>()

/** 双向绑定：执行 Agent / 工作区 / 命令模式 / 输入文本 / 附件 */
const agent_id = defineModel<number | null>('agent_id', { default: null })
const workspace_path = defineModel<string>('workspace_path', { default: '' })
const mode = defineModel<'plan' | 'goal'>('mode', { default: 'plan' })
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

/* ------------------------------ 工作区 ------------------------------ */

/** 进入手动编辑：填入当前值并聚焦选中，便于补全绝对路径 */
async function start_edit_ws(): Promise<void> {
  ws_draft.value = workspace_path.value
  ws_editing.value = true
  await nextTick()
  ws_input.value?.focus()
  ws_input.value?.select()
}

/** 提交手动编辑 */
function commit_ws(): void {
  if (!ws_editing.value) return
  workspace_path.value = ws_draft.value.trim()
  ws_editing.value = false
}

/** 清除工作区 */
function clear_ws(): void {
  workspace_path.value = ''
  ws_editing.value = false
}

/** 目录树选择器显隐 */
const picker_open = ref(false)

/** 点击工作区按钮：打开目录树选择器（后端列目录，点选即得绝对路径） */
function pick_workspace(): void {
  picker_open.value = true
}

/** 目录树选中回调 */
function on_workspace_picked(path: string): void {
  workspace_path.value = path
  ws_editing.value = false
}

/* ------------------------------ 附件 ------------------------------ */

/** 点击「+ 添加文件」：调起原生文件选择（上传中禁用，避免并发重入） */
function pick_files(): void {
  if (uploading.value) return
  file_input.value?.click()
}

/** 文件选择结果：逐个真实上传（POST /files/upload），成功后按 Attachment{type:'file', path} 追加 chip */
async function on_files_picked(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  if (!files.length) return
  uploading.value = true
  const added: Attachment[] = []
  let failed = 0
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
  uploading.value = false
  if (failed > 0) {
    ElMessage.error(failed === files.length ? '文件上传失败' : `${failed} 个文件上传失败`)
  }
}

/** 移除某个附件 chip */
function remove_attachment(index: number): void {
  attachments.value = attachments.value.filter((_, i) => i !== index)
}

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

const menu_kind = ref<MenuKind>('none')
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
    meta: '计划优先：先出计划再执行',
    badge: 'P',
    run: () => {
      mode.value = 'plan'
    }
  },
  {
    key: 'goal',
    label: '/goal',
    meta: '自主完成：一口气做到结束',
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

/** 键盘：菜单打开时接管 ↑↓ / Enter / Tab / Esc */
function on_keydown(event: KeyboardEvent): void {
  // 菜单关闭时只管导航之外的事（打开由 input 事件负责，那里字符已经落进 DOM）
  if (menu_kind.value === 'none') return
  const count = menu_items.value.length
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    if (count) menu_index.value = (menu_index.value + 1) % count
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    if (count) menu_index.value = (menu_index.value - 1 + count) % count
  } else if (event.key === 'Enter' || event.key === 'Tab') {
    // Ctrl+Enter 是发送，不抢
    if (event.ctrlKey || event.metaKey) return
    event.preventDefault()
    accept_menu()
  } else if (event.key === 'Escape') {
    event.preventDefault()
    close_menu()
  }
}

function submit(): void {
  const value = text.value.trim()
  if (!value) return
  emit('submit', value)
  text.value = ''
}

/* ------------------------- 输入框自适应高度（1~10 行） ------------------------ */

/** 输入区 textarea 引用（用于按内容测量高度） */
const textarea_ref = ref<HTMLTextAreaElement | null>(null)

/** 单行高度（15px × 1.65 行高 ≈ 25px） */
const LINE_HEIGHT_PX = 25
/** 最大展示 10 行，超出后内部滚动（主流 Agent 应用的一致做法） */
const MAX_ROWS = 10

/**
 * 按内容重算 textarea 高度。
 * 关键点：先把 height 置 auto 才能拿到真实 scrollHeight（否则只会越撑越大）。
 */
function auto_resize(): void {
  const el = textarea_ref.value
  if (!el) return
  el.style.height = 'auto'
  const max = LINE_HEIGHT_PX * MAX_ROWS
  const next = Math.min(el.scrollHeight, max)
  el.style.height = `${next}px`
  el.style.overflowY = el.scrollHeight > max ? 'auto' : 'hidden'
}

watch(text, () => {
  void nextTick(auto_resize)
})

onMounted(auto_resize)
</script>

<template>
  <div class="composer">
    <div class="composer__ctx">
      <span class="composer__ctx-label mono">上下文</span>

      <!-- 工作区：按钮式（点击选择文件夹；已设置时可点击编辑为绝对路径） -->
      <span v-if="ws_editing" class="chip mono chip--ws is-editing">
        <span class="chip__key">工作区</span>
        <input
          ref="ws_input"
          v-model="ws_draft"
          class="chip__input"
          placeholder="工作区绝对路径"
          @keydown.enter.prevent="commit_ws"
          @keydown.esc.prevent="ws_editing = false"
          @blur="commit_ws"
        />
      </span>
      <span v-else-if="workspace_path" class="chip mono chip--ws">
        <button type="button" class="chip__key" title="重新选择工作区文件夹" @click="pick_workspace">
          工作区
        </button>
        <button type="button" class="chip__val" title="点击编辑为绝对路径" @click="start_edit_ws">
          {{ workspace_path }}
        </button>
        <button type="button" class="chip__x" title="清除工作区" @click="clear_ws">×</button>
      </span>
      <button
        v-else
        type="button"
        class="chip chip--add mono"
        title="选择工作区文件夹"
        @click="pick_workspace"
      >
        + 工作区
      </button>

      <!-- 附件 chips（可移除） -->
      <span v-for="(a, i) in attachments" :key="`${a.type}-${i}`" class="chip mono chip--att">
        <span class="chip__key">{{ attach_type_label(a.type) }}</span>
        <span class="chip__val">{{ attachment_label(a) }}</span>
        <button type="button" class="chip__x" title="移除附件" @click="remove_attachment(i)">×</button>
      </span>

      <!-- 添加文件 -->
      <button
        type="button"
        class="chip chip--add mono"
        title="添加文件作为任务附件"
        :disabled="uploading"
        @click="pick_files"
      >
        {{ uploading ? '上传中…' : '+ 添加文件' }}
      </button>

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

    <div class="composer__box">
      <!-- 内联菜单：/ 斜杠命令 与 @ 上下文引用（挂在输入框上方，不遮内容） -->
      <Transition name="cmenu">
        <div
          v-if="menu_kind !== 'none'"
          class="cmenu"
          role="listbox"
          :aria-label="menu_kind === 'slash' ? '斜杠命令' : '引用上下文'"
        >
          <div class="cmenu__head">
            <span class="cmenu__kind mono">{{ menu_kind === 'slash' ? '命令' : '引用' }}</span>
            <span class="cmenu__hint mono">
              {{ menu_kind === 'at' && at_loading ? '读取中…' : `${menu_items.length} 项` }}
            </span>
          </div>
          <button
            v-for="(item, i) in menu_items"
            :key="item.key"
            type="button"
            class="cmenu__row"
            :class="{ 'is-active': i === menu_index }"
            role="option"
            :aria-selected="i === menu_index"
            @mouseenter="menu_index = i"
            @mousedown.prevent="menu_index = i; accept_menu()"
          >
            <span class="cmenu__badge mono">{{ item.badge }}</span>
            <span class="cmenu__label">{{ item.label }}</span>
            <span class="cmenu__meta mono">{{ item.meta }}</span>
          </button>
          <div v-if="!menu_items.length" class="cmenu__empty mono">
            {{ menu_kind === 'at' ? '没有可引用的产出或技能' : '没有匹配的命令' }}
          </div>
        </div>
      </Transition>

      <textarea
        ref="textarea_ref"
        v-model="text"
        rows="1"
        placeholder="描述任务…（/ 命令 · @ 引用 · Ctrl+Enter 发送）"
        @input="detect_trigger"
        @keydown="on_keydown"
        @keydown.enter.ctrl.prevent="submit"
        @click="detect_trigger"
        @blur="close_menu"
      />
      <div class="composer__bar">
        <div class="composer__modes">
          <select v-model="agent_id" class="composer__select" title="执行 Agent（真实：Agent 列表）">
            <option :value="null" disabled>选择执行 Agent</option>
            <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.name }}</option>
          </select>
          <button v-ripple class="mode" :class="{ on: mode === 'plan' }" @click="mode = 'plan'">
            <span class="mono">plan</span> 计划优先
          </button>
          <button v-ripple class="mode" :class="{ on: mode === 'goal' }" @click="mode = 'goal'">
            <span class="mono">goal</span> 自主完成
          </button>
        </div>
        <div class="composer__acts">
          <!-- 执行中：停止就在发送键旁边，不藏在列表里 -->
          <button
            v-if="can_stop"
            v-ripple
            type="button"
            class="btn composer__stop"
            :disabled="stopping"
            title="停止当前任务"
            @click="emit('stop')"
          >
            <span class="composer__stop-mark" aria-hidden="true" />
            {{ stopping ? '停止中…' : '停止' }}
          </button>
          <button
            v-ripple
            v-magnetic="4"
            class="btn btn-primary composer__send"
            :disabled="disabled || submitting"
            @click="submit"
          >
            {{ submitting ? '提交中…' : (submit_label || '发送') }}
          </button>
        </div>
      </div>
      <div class="composer__hint">{{ hint }}</div>
    </div>
  </div>
</template>

<style scoped>
/*
 * 输入条（制图世界）：
 *   - 输入框是一张"待填写的字段"：直角、细线、聚焦时加 3px 方环，不是圆角卡片；
 *   - 模式切换是分段控件，选中项用 2px 底线 + 浅底，不用实心色块；
 *   - 发送按钮实底直角，带涟漪与轻微磁吸。
 */
.composer {
  border-top: 1px solid var(--border-strong);
  padding: var(--sp-2) 0 var(--sp-3);
  flex-shrink: 0;
}
.composer__ctx {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex-wrap: wrap;
  font-size: var(--fs-xs);
  color: var(--text-3);
  margin-bottom: var(--sp-2);
}
.composer__ctx-label {
  font-family: var(--font-cond);
  /* 眉标是中文，不吃「微号仅装饰」的豁免；字距随之收窄，否则 12px 会散开 */
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--text-3);
  margin-right: 2px;
}

/* chip：方形细线标签 */
.chip--ws,
.chip--att {
  padding: 2px var(--sp-1) 2px var(--sp-2);
  gap: var(--sp-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
}
.chip--ws.is-editing {
  padding: 2px var(--sp-2);
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--ring);
}
.chip__key {
  display: inline-flex;
  align-items: center;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--text-3);
  font: inherit;
  font-size: var(--fs-xs);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  cursor: pointer;
}
.chip__val {
  display: inline-flex;
  align-items: center;
  max-width: 240px;
  padding: 0 2px;
  border: none;
  background: transparent;
  color: var(--accent-text);
  font: inherit;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: pointer;
}
.chip__val:hover,
.chip__key:hover {
  color: var(--accent);
}
.chip__x {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 15px;
  height: 15px;
  padding: 0;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-3);
  font: inherit;
  font-size: var(--fs-xs);
  line-height: 1;
  cursor: pointer;
  transition: background var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out);
}
.chip__x:hover {
  opacity: 1;
  color: var(--st-error);
  background: var(--surface-3);
}
.chip__input {
  width: 190px;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--accent-text);
  font-family: var(--font-mono);
  font-size: var(--fs-sm);
}
.chip__input:focus {
  outline: none;
  box-shadow: none;
}

/* 「+」chip：虚线 = 待补充字段，制图里的常见约定 */
.chip--add {
  padding: 2px var(--sp-2);
  border-radius: var(--radius-sm);
  background: transparent;
  border: 1px dashed var(--border-strong);
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  cursor: pointer;
  transition:
    border-color var(--dur-mid) var(--ease-out),
    color var(--dur-mid) var(--ease-out),
    background var(--dur-mid) var(--ease-out);
}
.chip--add:hover:not(:disabled) {
  border-color: var(--accent);
  border-style: solid;
  color: var(--accent);
  background: var(--accent-tint);
}
.chip--add:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* ---------- 内联菜单：/ 命令 与 @ 引用 ---------- */
/*
 * 它是一张"弹出的字段表"，不是浮夸的卡片：
 * 直角、发丝边、顶部 2px 主线收口，行内角标等宽、元信息右对齐。
 */
.cmenu {
  position: absolute;
  left: -1px;
  right: -1px;
  bottom: calc(100% + 6px);
  z-index: 20;
  max-height: 268px;
  overflow-y: auto;
  background: var(--surface-elevated);
  border: 1px solid var(--border-strong);
  border-top: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  box-shadow: var(--shadow-lg);
  padding: 0 0 var(--sp-1);
}
.cmenu__head {
  position: sticky;
  top: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sp-1) var(--sp-2) var(--sp-1);
  background: var(--surface-elevated);
  border-bottom: 1px solid var(--border);
}
.cmenu__kind {
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-3);
}
.cmenu__hint {
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-4);
}
.cmenu__row {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--sp-2);
  width: 100%;
  padding: var(--sp-1) var(--sp-2);
  text-align: left;
  color: var(--text-2);
  transition: background var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out);
}
.cmenu__row.is-active {
  background: var(--accent-tint);
  color: var(--text);
}
.cmenu__badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 17px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  font-weight: var(--fw-bold);
  letter-spacing: 0.08em;
  color: var(--text-3);
}
.cmenu__row.is-active .cmenu__badge {
  border-color: var(--border-accent);
  color: var(--accent-text);
}
.cmenu__label {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: var(--fs-sm);
}
.cmenu__meta {
  flex: none;
  font-size: var(--fs-micro);
  letter-spacing: 0.02em;
  color: var(--text-4);
  white-space: nowrap;
}
.cmenu__empty {
  padding: var(--sp-2) var(--sp-2);
  font-size: var(--fs-xs);
  color: var(--text-4);
}

/* 弹层出现：从下往上"贴"上来，140ms，不弹 */
.cmenu-enter-active,
.cmenu-leave-active {
  transition:
    opacity 140ms var(--ease-out),
    transform 140ms var(--ease-out);
}
.cmenu-enter-from,
.cmenu-leave-to {
  opacity: 0;
  transform: translateY(4px);
}

.composer__hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

/* 输入框：一个待填写的字段 */
.composer__box {
  position: relative;
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md);
  padding: var(--sp-3) var(--sp-3) var(--sp-2);
  transition:
    border-color var(--dur-mid) var(--ease-out),
    box-shadow var(--dur-mid) var(--ease-out);
}
/* 左上角刻线：提示"这是可输入区域"（柔化：2px 墨角 → 发丝角） */
.composer__box::before {
  content: '';
  position: absolute;
  left: -1px;
  top: -1px;
  width: 9px;
  height: 9px;
  border-left: var(--line-hair) solid var(--text-4);
  border-top: var(--line-hair) solid var(--text-4);
  transition: border-color var(--dur-mid) var(--ease-out);
  pointer-events: none;
}
.composer__box:hover {
  border-color: var(--text-4);
}
.composer__box:focus-within {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--ring);
}
.composer__box:focus-within::before {
  border-color: var(--accent);
}
.composer__box textarea {
  display: block;
  width: 100%;
  background: none;
  border: none;
  padding: 1px 0;
  resize: none;
  font-size: var(--fs-md);
  line-height: var(--lh-base);
  color: var(--text);
  min-height: 25px;
  max-height: 250px;
  overflow-y: hidden;
  transition: height var(--dur-fast) var(--ease-out);
}
.composer__box textarea:focus {
  box-shadow: none;
  background: none;
}
.composer__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  margin-top: var(--sp-2);
  padding-top: var(--sp-2);
  border-top: 1px solid var(--border);
  flex-wrap: wrap;
}
.composer__modes {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
  flex-wrap: wrap;
}
.composer__select {
  padding: var(--sp-1) var(--sp-2);
  font-size: var(--fs-sm);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border-color: var(--border);
  color: var(--text-2);
  transition: border-color var(--dur-mid) var(--ease-out), color var(--dur-mid) var(--ease-out);
}
.composer__select:hover {
  border-color: var(--border-strong);
  color: var(--text);
}

/* 模式切换：分段控件，选中项用底线而非实心块 */
.mode {
  position: relative;
  overflow: hidden;
  padding: var(--sp-1) var(--sp-3);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--text-3);
  border: 1px solid transparent;
  transition:
    background var(--dur-mid) var(--ease-out),
    color var(--dur-mid) var(--ease-out),
    border-color var(--dur-mid) var(--ease-out);
}
.mode .mono {
  font-size: var(--fs-micro);
  letter-spacing: 0.04em;
  opacity: 0.75;
}
.mode:hover:not(.on) {
  background: var(--surface-2);
  color: var(--text-2);
}
.mode.on {
  background: var(--accent-tint);
  border-color: var(--border-accent);
  color: var(--accent-text);
  font-weight: var(--fw-semibold);
}
.mode.on .mono {
  opacity: 1;
}
.mode.on::after {
  content: '';
  position: absolute;
  left: 8px;
  right: 8px;
  bottom: 0;
  height: 2px;
  background: var(--accent);
}

.composer__acts {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
}
/* 发送按钮：实底直角 */
.composer__send {
  padding: var(--sp-2) var(--sp-5);
  border-radius: var(--radius-sm);
  font-size: var(--fs-base);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.01em;
}
.composer__stop {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-sm);
  border: 1px solid color-mix(in srgb, var(--st-error) 42%, transparent);
  background: transparent;
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--st-error);
  transition:
    background var(--dur-mid) var(--ease-out),
    border-color var(--dur-mid) var(--ease-out);
}
.composer__stop:hover:not(:disabled) {
  background: var(--st-error-tint);
  border-color: var(--st-error);
}
.composer__stop:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
/* 停止标记：一个方点，制图里的"终止符" */
.composer__stop-mark {
  width: 7px;
  height: 7px;
  background: currentColor;
  border-radius: 1px;
}

.composer__send:disabled {
  opacity: 0.4;
  cursor: not-allowed;
  box-shadow: none;
}
.composer__hint {
  margin-top: var(--sp-2);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text-3);
  line-height: var(--lh-tight);
}
</style>

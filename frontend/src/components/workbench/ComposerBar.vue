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
 *   - 网页端无法获取所选文件夹的真实绝对路径：工作区优先调起系统文件夹选择器
 *     （File System Access API，回退 webkitdirectory），取到的仅为文件夹名，故 chip 支持点击手动补全为绝对路径
 *     （后端 workspace_path 需绝对路径）。
 */
import { nextTick, ref } from 'vue'
import type { Attachment } from '@/api/task'
import { uploadFile } from '@/api/file'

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
}>()

const emit = defineEmits<{ submit: [text: string] }>()

/** 双向绑定：执行 Agent / 工作区 / 命令模式 / 输入文本 / 附件 */
const agent_id = defineModel<number | null>('agent_id', { default: null })
const workspace_path = defineModel<string>('workspace_path', { default: '' })
const mode = defineModel<'plan' | 'goal'>('mode', { default: 'plan' })
const text = defineModel<string>('text', { default: '' })
/** 任务附件（真实：TaskDetail.attachments 初始化，用户可增删） */
const attachments = defineModel<Attachment[]>('attachments', { default: () => [] })

/** 隐藏的原生选择器：目录（webkitdirectory 回退）与文件（附件） */
const dir_input = ref<HTMLInputElement | null>(null)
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

/** 选择结果落地：浏览器只给到文件夹名，先填入并进入编辑态方便补全绝对路径 */
function apply_picked_dir(name: string): void {
  workspace_path.value = name
  void start_edit_ws()
}

/** 点击工作区按钮：优先系统文件夹选择器，回退 webkitdirectory，再回退手动编辑 */
function pick_workspace(): void {
  const win = window as Window & { showDirectoryPicker?: () => Promise<{ name?: string }> }
  if (typeof win.showDirectoryPicker === 'function') {
    win
      .showDirectoryPicker()
      .then((handle) => apply_picked_dir(handle?.name ?? ''))
      .catch(() => undefined)
    return
  }
  if (dir_input.value) {
    dir_input.value.click()
    return
  }
  void start_edit_ws()
}

/** webkitdirectory 回退：从首个文件相对路径推导顶层文件夹名 */
function on_dir_picked(event: Event): void {
  const input = event.target as HTMLInputElement
  const first = input.files && input.files[0]
  const rel = first?.webkitRelativePath || first?.name || ''
  apply_picked_dir(rel.split('/')[0] || '')
  input.value = ''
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

function submit(): void {
  const value = text.value.trim()
  if (!value) return
  emit('submit', value)
  text.value = ''
}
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
        <span class="chip__key">{{ a.type === 'file' ? '文件' : a.type }}</span>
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
        ref="dir_input"
        type="file"
        class="composer__hidden"
        :webkitdirectory="true"
        multiple
        tabindex="-1"
        aria-hidden="true"
        @change="on_dir_picked"
      />
      <input
        ref="file_input"
        type="file"
        class="composer__hidden"
        multiple
        tabindex="-1"
        aria-hidden="true"
        @change="on_files_picked"
      />
    </div>

    <div class="composer__box">
      <textarea
        v-model="text"
        rows="2"
        placeholder="描述任务…（Ctrl+Enter 发送）"
        @keydown.enter.ctrl.prevent="submit"
      />
      <div class="composer__bar">
        <div class="composer__modes">
          <select v-model="agent_id" class="composer__select" title="执行 Agent（真实：Agent 列表）">
            <option :value="null" disabled>选择执行 Agent</option>
            <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.name }}</option>
          </select>
          <button class="mode" :class="{ on: mode === 'plan' }" @click="mode = 'plan'">
            <span class="mono">plan</span> 计划优先
          </button>
          <button class="mode" :class="{ on: mode === 'goal' }" @click="mode = 'goal'">
            <span class="mono">goal</span> 自主完成
          </button>
        </div>
        <div class="composer__acts">
          <button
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
.composer {
  border-top: 1px solid var(--border);
  padding: 10px 0 14px;
  flex-shrink: 0;
}
.composer__ctx {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 11px;
  color: var(--text-3);
  margin-bottom: 8px;
}
.composer__ctx-label {
  color: var(--text-3);
}

/* 按钮式 chip：icon/标签 + 值 + 移除 */
.chip--ws,
.chip--att {
  padding: 2px 4px 2px 10px;
  gap: 4px;
}
.chip--ws.is-editing {
  padding: 2px 8px;
}
.chip__key {
  display: inline-flex;
  align-items: center;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--accent-text);
  opacity: 0.75;
  font: inherit;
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
  text-decoration: underline;
}
.chip__x {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: var(--accent-text);
  font: inherit;
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
  opacity: 0.7;
}
.chip__x:hover {
  opacity: 1;
  background: rgb(255 255 255 / 0.12);
}
.chip__input {
  width: 190px;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--accent-text);
  font-family: var(--font-mono);
  font-size: 12px;
}
.chip__input:focus {
  outline: none;
}

/* 虚线「添加」chip 按钮 */
.chip--add {
  padding: 3px 12px;
  background: transparent;
  border: 1px dashed var(--border-strong);
  color: var(--text-3);
  font-family: var(--font-mono);
  cursor: pointer;
  transition: border-color 0.15s ease, color 0.15s ease, background 0.15s ease;
}
.chip--add:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent-text);
  background: var(--accent-tint);
}
.chip--add:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* 隐藏的原生选择器（保留可编程 click） */
.composer__hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

.composer__box {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: 10px 12px;
}
.composer__box textarea {
  width: 100%;
  background: none;
  border: none;
  padding: 2px 0;
  resize: none;
}
.composer__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
  flex-wrap: wrap;
}
.composer__modes {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.composer__select {
  padding: 5px 8px;
  font-size: 12px;
  border-radius: var(--radius-sm);
}
.mode {
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 12px;
  color: var(--text-3);
  border: 1px solid transparent;
}
.mode.on {
  background: var(--accent-tint);
  color: var(--accent-text);
}
.composer__acts {
  display: flex;
  align-items: center;
  gap: 8px;
}
.composer__send {
  padding: 7px 18px;
}
.composer__send:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.composer__hint {
  margin-top: 8px;
  font-size: 11px;
  color: var(--text-3);
  line-height: 1.5;
}
</style>
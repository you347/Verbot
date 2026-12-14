<script setup lang="ts">
/**
 * 本文件用途：设置页「MCP 与集成」（2026-12-11）。
 * 依据：需求「MCP 服务器统一管理 + Agent 勾选绑定；内置 Gitee / QQ 邮箱预设」。
 * 说明：
 *   - 凭据只入站（加密落库），列表只显示掩码；编辑时留空=保留旧值；
 *   - 连接测试经 Java 转发 Python 建连并拉取工具目录；
 *   - Agent 绑定入口在「智能体」编辑弹窗（全局服务器 + Agent 勾选）。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import { ElMessage } from '@/ui/message'
import SwitchHost from '@/components/ui/SwitchHost.vue'
import {
  createMcpServer,
  deleteMcpServer,
  listMcpPresets,
  listMcpServers,
  testMcpServer,
  updateMcpServer,
  type McpPreset,
  type McpServerItem
} from '@/api/mcp'

interface EnvRow {
  key: string
  value: string
  /** 掩码（编辑时作为占位提示，不回填明文） */
  mask: string
  secret: boolean
  label: string
}

/** embedded=true：作为插件市场 MCP 标签内容渲染（隐藏页面标题，只保留操作区）。 */
const props = withDefaults(defineProps<{ embedded?: boolean }>(), { embedded: false })

const servers = ref<McpServerItem[]>([])
const presets = ref<McpPreset[]>([])
const loading = ref(false)
const error = ref('')
const testing_id = ref<number | null>(null)

const dialog_visible = ref(false)
const editing_id = ref<number | null>(null)
const submitting = ref(false)
/** JSON 导入（兼容 Claude/Cursor 的 mcpServers 配置格式） */
const import_visible = ref(false)
const import_text = ref('')
const importing = ref(false)

const form = reactive({
  name: '',
  preset_key: '' as string,
  transport: 'stdio' as 'stdio' | 'http',
  command: '',
  args_text: '',
  url: '',
  env_rows: [] as EnvRow[],
  header_rows: [] as EnvRow[],
  allowed_tools_text: '',
  enabled: true
})

const preset_options = computed(() => [
  ...presets.value.map((preset) => ({ label: `${preset.name} · ${preset.description}`, value: preset.key })),
  { label: '自定义服务器', value: '' }
])

const preset_map = computed(() => new Map(presets.value.map((preset) => [preset.key, preset])))

function empty_row(key = '', label = '', secret = false, mask = ''): EnvRow {
  return { key, value: '', mask, secret, label }
}

function reset_form(): void {
  form.name = ''
  form.preset_key = ''
  form.transport = 'stdio'
  form.command = ''
  form.args_text = ''
  form.url = ''
  form.env_rows = []
  form.header_rows = []
  form.allowed_tools_text = ''
  form.enabled = true
}

function open_create(): void {
  editing_id.value = null
  reset_form()
  // 默认第一个预设，减少手填
  if (presets.value.length) {
    apply_preset(presets.value[0].key)
  }
  dialog_visible.value = true
}

function open_edit(server: McpServerItem): void {
  editing_id.value = server.id
  reset_form()
  form.name = server.name
  form.preset_key = server.preset_key ?? ''
  form.transport = server.transport
  form.command = server.command ?? ''
  form.args_text = (server.args ?? []).join('\n')
  form.url = server.url ?? ''
  form.allowed_tools_text = (server.allowed_tools ?? []).join('\n')
  form.enabled = server.enabled
  form.env_rows = Object.entries(server.env ?? {}).map(([key, mask]) =>
    empty_row(key, '', true, mask)
  )
  form.header_rows = Object.entries(server.headers ?? {}).map(([key, mask]) =>
    empty_row(key, '', true, mask)
  )
  if (!form.env_rows.length && server.transport === 'stdio') form.env_rows.push(empty_row())
  if (!form.header_rows.length && server.transport === 'http') form.header_rows.push(empty_row())
  dialog_visible.value = true
}

function apply_preset(key: string): void {
  form.preset_key = key
  const preset = preset_map.value.get(key)
  if (!preset) {
    if (editing_id.value === null) {
      form.name = ''
      form.transport = 'stdio'
      form.command = ''
      form.args_text = ''
      form.url = ''
      form.env_rows = [empty_row()]
      form.header_rows = []
    }
    return
  }
  form.name = preset.name
  form.transport = preset.transport
  form.command = preset.command ?? ''
  form.args_text = (preset.args ?? []).join('\n')
  form.url = preset.url ?? ''
  form.env_rows = preset.env_fields.map((field) =>
    empty_row(field.key, field.label, field.secret)
  )
  form.header_rows = []
}

function on_preset_change(): void {
  apply_preset(form.preset_key)
}

function status_text(server: McpServerItem): string {
  if (server.last_status === 'ok') return '已连接'
  if (server.last_status === 'error') return '连接失败'
  return '未测试'
}

function status_class(server: McpServerItem): string {
  if (server.last_status === 'ok') return 'is-ok'
  if (server.last_status === 'error') return 'is-error'
  return 'is-unknown'
}

function describe(server: McpServerItem): string {
  const parts: string[] = []
  if (server.transport === 'stdio') {
    parts.push([server.command, ...(server.args ?? [])].filter(Boolean).join(' '))
  } else {
    parts.push(server.url ?? '')
  }
  const env_keys = Object.keys(server.env ?? {})
  if (env_keys.length) parts.push(`env: ${env_keys.join(', ')}`)
  const header_keys = Object.keys(server.headers ?? {})
  if (header_keys.length) parts.push(`headers: ${header_keys.join(', ')}`)
  if (server.allowed_tools?.length) parts.push(`工具: ${server.allowed_tools.join(', ')}`)
  return parts.filter(Boolean).join(' · ')
}

async function load_all(): Promise<void> {
  error.value = ''
  loading.value = true
  try {
    const [preset_rows, server_rows] = await Promise.all([
      listMcpPresets(),
      listMcpServers(true)
    ])
    presets.value = preset_rows
    servers.value = server_rows
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载 MCP 服务器失败'
  } finally {
    loading.value = false
  }
}

function rows_to_map(rows: EnvRow[]): Record<string, string> {
  const map: Record<string, string> = {}
  for (const row of rows) {
    const key = row.key.trim()
    if (!key) continue
    map[key] = row.value
  }
  return map
}

function text_to_list(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
}

async function handle_submit(): Promise<void> {
  const name = form.name.trim()
  if (!name) {
    ElMessage.warning('请填写服务器名称')
    return
  }
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(name) || name.includes('__')) {
    ElMessage.warning('名称只允许字母/数字/下划线/短横线（不含双下划线），长度 1-64')
    return
  }
  if (form.transport === 'stdio' && !form.command.trim()) {
    ElMessage.warning('stdio 传输需要填写启动命令')
    return
  }
  if (form.transport === 'http' && !/^https?:\/\//.test(form.url.trim())) {
    ElMessage.warning('http 传输需要填写 http(s):// 地址')
    return
  }

  const payload = {
    name,
    transport: form.transport,
    command: form.transport === 'stdio' ? form.command.trim() : null,
    args: form.transport === 'stdio' ? text_to_list(form.args_text) : [],
    url: form.transport === 'http' ? form.url.trim() : null,
    env: form.transport === 'stdio' ? rows_to_map(form.env_rows) : {},
    headers: form.transport === 'http' ? rows_to_map(form.header_rows) : {},
    allowed_tools: text_to_list(form.allowed_tools_text),
    enabled: form.enabled
  }

  submitting.value = true
  try {
    if (editing_id.value === null) {
      await createMcpServer({ ...payload, preset_key: form.preset_key || null })
      ElMessage.success('MCP 服务器已添加，请测试连接')
    } else {
      await updateMcpServer(editing_id.value, payload)
      ElMessage.success('MCP 服务器已更新，请重新测试连接')
    }
    dialog_visible.value = false
    await load_all()
  } catch {
    // request.ts 已统一提示
  } finally {
    submitting.value = false
  }
}

async function toggle(server: McpServerItem, value: string | number | boolean): Promise<void> {
  try {
    await updateMcpServer(server.id, { enabled: Boolean(value) })
    await load_all()
  } catch {
    // 失败时保持服务端状态
    await load_all()
  }
}

async function test_connection(server: McpServerItem): Promise<void> {
  testing_id.value = server.id
  try {
    const result = await testMcpServer(server.id)
    if (result.ok) {
      ElMessage.success(`连接成功：拉取到 ${result.tools.length} 个工具`)
    } else {
      ElMessage.warning(`连接失败：${result.error || '未知错误'}`)
    }
    await load_all()
  } catch {
    // request.ts 已统一提示
  } finally {
    testing_id.value = null
  }
}

async function remove_server(server: McpServerItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除「${server.name}」会同时解除所有 Agent 的绑定，确定删除？`,
      '删除确认',
      { type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await deleteMcpServer(server.id)
    ElMessage.success('已删除')
    await load_all()
  } catch {
    // request.ts 已统一提示
  }
}

/* -------------------------------------------------------------------------- */
/* JSON 导入（mcpServers 格式）                                               */
/* -------------------------------------------------------------------------- */

interface ImportEntry {
  name: string
  transport: 'stdio' | 'http'
  command: string | null
  args: string[]
  url: string | null
  env: Record<string, string>
  headers: Record<string, string>
}

function string_map(value: unknown): Record<string, string> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
  const map: Record<string, string> = {}
  for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
    if (item == null) continue
    map[key] = String(item)
  }
  return map
}

function to_entry(name: string, raw: unknown): ImportEntry | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const cfg = raw as Record<string, unknown>
  const url = typeof cfg.url === 'string' && cfg.url.trim() ? cfg.url.trim() : null
  const command = typeof cfg.command === 'string' && cfg.command.trim() ? cfg.command.trim() : null
  const transport: 'stdio' | 'http' = url ? 'http' : 'stdio'
  if (transport === 'stdio' && !command) return null
  return {
    name,
    transport,
    command: transport === 'stdio' ? command : null,
    args: Array.isArray(cfg.args) ? cfg.args.map((arg) => String(arg)) : [],
    url,
    env: transport === 'stdio' ? string_map(cfg.env) : {},
    headers: transport === 'http' ? string_map(cfg.headers) : {}
  }
}

function parse_import(text: string): ImportEntry[] {
  const parsed = JSON.parse(text)
  const entries: ImportEntry[] = []
  if (Array.isArray(parsed)) {
    for (const item of parsed) {
      if (!item || typeof item !== 'object') continue
      const name = String((item as Record<string, unknown>).name ?? '')
      const entry = to_entry(name, item)
      if (entry) entries.push(entry)
    }
    return entries
  }
  if (!parsed || typeof parsed !== 'object') return entries
  const raw = parsed as Record<string, unknown>
  const map = raw.mcpServers && typeof raw.mcpServers === 'object'
    ? (raw.mcpServers as Record<string, unknown>)
    : raw
  for (const [name, cfg] of Object.entries(map)) {
    const entry = to_entry(name, cfg)
    if (entry) entries.push(entry)
  }
  return entries
}

/** 服务器名安全化（沿用后端规则：字母/数字/下划线/短横线，无 __，≤64）。 */
function safe_name(raw: string, used: Set<string>): string {
  const base = (raw || 'server')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/__+/g, '_')
    .replace(/^-+|-+$/g, '')
    .slice(0, 64) || 'server'
  let candidate = base
  let index = 2
  while (used.has(candidate)) {
    candidate = `${base}-${index++}`.slice(0, 64)
  }
  used.add(candidate)
  return candidate
}

async function handle_import(): Promise<void> {
  let entries: ImportEntry[]
  try {
    entries = parse_import(import_text.value)
  } catch {
    ElMessage.warning('JSON 解析失败，请检查格式')
    return
  }
  if (!entries.length) {
    ElMessage.warning('未找到可导入的服务器（支持 mcpServers 对象或数组）')
    return
  }
  importing.value = true
  const used = new Set(servers.value.map((server) => server.name))
  let imported = 0
  let failed = 0
  for (const entry of entries) {
    try {
      await createMcpServer({
        name: safe_name(entry.name, used),
        transport: entry.transport,
        command: entry.command,
        args: entry.args,
        url: entry.url,
        env: entry.env,
        headers: entry.headers,
        enabled: true
      })
      imported += 1
    } catch {
      failed += 1
    }
  }
  importing.value = false
  import_visible.value = false
  import_text.value = ''
  await load_all()
  if (imported) ElMessage.success(`已导入 ${imported} 个服务器，请逐个测试连接`)
  if (failed) ElMessage.warning(`${failed} 个服务器导入失败（名称冲突或字段不合法）`)
}

onMounted(load_all)
</script>

<template>
  <div class="verbot-page mcp" :class="{ 'mcp--embedded': props.embedded }">
    <header class="mcp__head">
      <div v-if="!props.embedded">
        <h1>MCP 与集成</h1>
        <p>统一管理外部工具服务器（内置 Gitee / QQ 邮箱，也支持自定义 stdio / http），再到 Agent 编辑中勾选启用。</p>
      </div>
      <div class="mcp__head-actions">
        <button class="btn btn-ghost pg-btn" type="button" @click="import_visible = true">
          从 JSON 导入
        </button>
        <button class="btn btn-primary pg-btn" type="button" @click="open_create">
          + 添加服务器
        </button>
      </div>
    </header>

    <el-alert
      v-if="error"
      type="error"
      :closable="false"
      :title="`加载 MCP 服务器失败：${error}`"
    >
      <button class="btn btn-ghost btn-sm" type="button" @click="load_all">重试</button>
    </el-alert>

    <section class="card">
      <h2>服务器</h2>
      <p class="mcp__hint">
        凭据（Token / 授权码）加密存储，列表只显示掩码；修改配置后需要重新测试连接。
        工具命名空间为 <code>mcp__&lt;服务器名&gt;__&lt;工具名&gt;</code>。
      </p>

      <div v-if="loading" class="mcp__loading">加载中…</div>
      <div v-else-if="!servers.length" class="mcp__empty">
        <p>还没有 MCP 服务器。</p>
        <button class="btn btn-ghost btn-sm" type="button" @click="open_create">
          添加第一个（Gitee / QQ 邮箱）
        </button>
      </div>

      <div v-else class="mcp__list">
        <article v-for="server in servers" :key="server.id" class="mcp__row">
          <div class="mcp__row-main">
            <div class="mcp__row-title">
              <span class="mcp__name">{{ server.name }}</span>
              <span class="mcp__chip">{{ server.transport }}</span>
              <span v-if="server.preset_key" class="mcp__chip mcp__chip--preset">
                {{ server.preset_key }}
              </span>
              <span class="mcp__status" :class="status_class(server)">{{ status_text(server) }}</span>
              <span v-if="!server.enabled" class="mcp__chip">已停用</span>
            </div>
            <p class="mcp__desc">{{ describe(server) || '—' }}</p>
            <p v-if="server.last_status === 'error' && server.last_error" class="mcp__err">
              {{ server.last_error }}
            </p>
          </div>
          <div class="mcp__actions">
            <SwitchHost
              :model-value="server.enabled"
              @update:model-value="toggle(server, $event)"
            />
            <button
              class="btn btn-ghost btn-sm"
              type="button"
              :disabled="testing_id === server.id"
              @click="test_connection(server)"
            >
              {{ testing_id === server.id ? '测试中…' : '测试连接' }}
            </button>
            <button class="btn btn-ghost btn-sm" type="button" @click="open_edit(server)">
              编辑
            </button>
            <button class="btn btn-ghost btn-sm mcp__danger" type="button" @click="remove_server(server)">
              删除
            </button>
          </div>
        </article>
      </div>
    </section>

    <el-dialog
      v-model="import_visible"
      title="从 JSON 导入 MCP 服务器"
      width="640px"
      destroy-on-close
    >
      <p class="mcp__hint">
        支持 Claude / Cursor 的 <code>{"mcpServers": { ... }}</code> 配置格式，也支持服务器数组。
        导入后请逐个「测试连接」。
      </p>
      <el-input
        v-model="import_text"
        type="textarea"
        :rows="12"
        placeholder='{"mcpServers":{"my-server":{"command":"python","args":["-m","my_server"],"env":{"TOKEN":"..."}}}}'
      />
      <template #footer>
        <button class="btn btn-ghost btn-sm" type="button" @click="import_visible = false">
          取消
        </button>
        <button
          class="btn btn-primary btn-sm"
          type="button"
          :disabled="importing"
          @click="handle_import"
        >
          {{ importing ? '导入中…' : '导入' }}
        </button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="dialog_visible"
      :title="editing_id === null ? '添加 MCP 服务器' : '编辑 MCP 服务器'"
      width="640px"
      destroy-on-close
    >
      <div class="mcp-form">
        <div v-if="editing_id === null" class="field">
          <label>预设模板</label>
          <el-select v-model="form.preset_key" style="width: 100%" @change="on_preset_change">
            <el-option
              v-for="option in preset_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </div>

        <div class="field">
          <label>服务器名称（工具命名空间）</label>
          <el-input v-model="form.name" placeholder="如 gitee、qqmail、my_server" />
        </div>

        <div class="field">
          <label>传输方式</label>
          <el-radio-group v-model="form.transport">
            <el-radio-button label="stdio">stdio（本地子进程）</el-radio-button>
            <el-radio-button label="http">http（远程端点）</el-radio-button>
          </el-radio-group>
        </div>

        <template v-if="form.transport === 'stdio'">
          <div class="field">
            <label>启动命令</label>
            <el-input v-model="form.command" placeholder="如 python" />
          </div>
          <div class="field">
            <label>启动参数（每行一个）</label>
            <el-input
              v-model="form.args_text"
              type="textarea"
              :rows="3"
              placeholder="-m&#10;app.mcp.servers.gitee_server"
            />
          </div>
          <div class="field">
            <label>环境变量（凭据加密存储；编辑时留空=保留旧值）</label>
            <div
              v-for="(row, index) in form.env_rows"
              :key="`env-${index}`"
              class="mcp-form__kv"
            >
              <el-input
                v-model="row.key"
                placeholder="KEY"
                :disabled="editing_id !== null && !!row.mask"
              />
              <el-input
                v-model="row.value"
                :type="row.secret ? 'password' : 'text'"
                :placeholder="row.mask || '值'"
                show-password
              />
              <button
                class="btn btn-ghost btn-sm"
                type="button"
                @click="form.env_rows.splice(index, 1)"
              >
                移除
              </button>
            </div>
            <p v-for="row in form.env_rows.filter((item) => item.label)" :key="`hint-${row.key}`" class="mcp-form__hint">
              {{ row.key }}：{{ row.label }}
            </p>
            <button
              class="btn btn-ghost btn-sm"
              type="button"
              @click="form.env_rows.push(empty_row())"
            >
              + 添加变量
            </button>
          </div>
        </template>

        <template v-else>
          <div class="field">
            <label>端点 URL</label>
            <el-input v-model="form.url" placeholder="https://example.com/mcp" />
          </div>
          <div class="field">
            <label>请求头（凭据加密存储；编辑时留空=保留旧值）</label>
            <div
              v-for="(row, index) in form.header_rows"
              :key="`header-${index}`"
              class="mcp-form__kv"
            >
              <el-input
                v-model="row.key"
                placeholder="Header"
                :disabled="editing_id !== null && !!row.mask"
              />
              <el-input
                v-model="row.value"
                type="password"
                :placeholder="row.mask || '值'"
                show-password
              />
              <button
                class="btn btn-ghost btn-sm"
                type="button"
                @click="form.header_rows.splice(index, 1)"
              >
                移除
              </button>
            </div>
            <button
              class="btn btn-ghost btn-sm"
              type="button"
              @click="form.header_rows.push(empty_row())"
            >
              + 添加请求头
            </button>
          </div>
        </template>

        <div class="field">
          <label>允许暴露的工具（每行一个；留空=全部暴露）</label>
          <el-input
            v-model="form.allowed_tools_text"
            type="textarea"
            :rows="3"
            placeholder="如 search_repositories&#10;list_issues"
          />
        </div>

        <div class="field field--inline">
          <label>启用</label>
          <SwitchHost v-model="form.enabled" />
        </div>
      </div>

      <template #footer>
        <button class="btn btn-ghost btn-sm" type="button" @click="dialog_visible = false">
          取消
        </button>
        <button class="btn btn-primary btn-sm" type="button" :disabled="submitting" @click="handle_submit">
          {{ submitting ? '保存中…' : '保存' }}
        </button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.mcp {
  padding: 24px 28px 40px;
}
.mcp--embedded {
  padding: 0;
}
.mcp--embedded .mcp__head {
  justify-content: flex-end;
  margin-bottom: 12px;
}
.mcp__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
}
.mcp__head h1 {
  margin: 0 0 6px;
  font-size: 20px;
}
.mcp__head p {
  margin: 0;
  max-width: 640px;
  color: var(--text-3, #9b9b9b);
  font-size: 13px;
  line-height: 1.6;
}
.mcp__head-actions {
  display: flex;
  flex: none;
  gap: 8px;
}
.mcp__hint {
  margin: 0 0 14px;
  color: var(--text-3, #9b9b9b);
  font-size: 12px;
  line-height: 1.7;
}
.mcp__hint code {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--surface-2, rgba(255, 255, 255, 0.08));
  font-family: var(--font-code, ui-monospace, monospace);
}
.mcp__loading,
.mcp__empty {
  padding: 28px 0;
  text-align: center;
  color: var(--text-3, #9b9b9b);
  font-size: 13px;
}
.mcp__list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.mcp__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 16px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.08));
  border-radius: 10px;
  background: var(--surface-1, rgba(255, 255, 255, 0.02));
}
.mcp__row-main {
  min-width: 0;
}
.mcp__row-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.mcp__name {
  font-weight: 600;
  font-size: 14px;
}
.mcp__chip {
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--surface-2, rgba(255, 255, 255, 0.08));
  color: var(--text-2, #b4b4b4);
  font-size: 11px;
}
.mcp__chip--preset {
  color: #7aa7ff;
}
.mcp__status {
  font-size: 11px;
}
.mcp__status.is-ok {
  color: #4cc38a;
}
.mcp__status.is-error {
  color: #f07178;
}
.mcp__status.is-unknown {
  color: var(--text-3, #9b9b9b);
}
.mcp__desc {
  margin: 6px 0 0;
  color: var(--text-2, #b4b4b4);
  font-size: 12px;
  word-break: break-all;
}
.mcp__err {
  margin: 6px 0 0;
  color: #f07178;
  font-size: 12px;
  word-break: break-all;
}
.mcp__actions {
  display: flex;
  align-items: center;
  flex: none;
  gap: 6px;
}
.mcp__danger {
  color: #f07178;
}
.mcp-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.field > label {
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.field--inline {
  flex-direction: row;
  align-items: center;
  gap: 12px;
}
.mcp-form__kv {
  display: grid;
  grid-template-columns: 1fr 1.4fr auto;
  gap: 8px;
  align-items: center;
}
.mcp-form__hint {
  margin: 0;
  color: var(--text-3, #9b9b9b);
  font-size: 11px;
}
</style>

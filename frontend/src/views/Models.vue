<script setup lang="ts">
/**
 * 本文件用途：模型管理（设置型页面）—— 添加多个模型、独立启停、删除。
 * 依据契约：contracts/openapi/java-api.yaml 第四节 /api/v1/models（2026-12-10 追加）
 * 口径：
 *   - 一把 API Key 可挂多个模型；同一 Key 下模型名唯一，建后不可改；
 *   - 停用后不可被 Agent 选中/派发，但设置页仍可见（include_inactive=true）；
 *   - 被未删除 Agent 引用的模型不允许删除（后端 40301，页面提示先改绑）。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { listApiKeys, type ApiKey } from '@/api/auth'
import { ApiError } from '@/api/request'
import {
  createModel,
  deleteModel,
  listModels,
  updateModel,
  type ModelCreateRequest,
  type ModelItem,
  type ModelUpdateRequest,
  type ThinkingLevel
} from '@/api/models'
import { THINKING_LEVEL_LABELS } from '@/api/models'
import PageHeader from '@/components/pages/PageHeader.vue'
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'
import SwitchHost from '@/components/ui/SwitchHost.vue'

/** 全量模型（含停用项） */
const models = ref<ModelItem[]>([])
/** API Key 列表（添加模型时选择归属） */
const api_keys = ref<ApiKey[]>([])
const loading = ref(false)
const error = ref('')

/** 弹窗状态：create = 添加；edit = 编辑（Key 与模型名只读） */
const dialog_visible = ref(false)
const mode = ref<'create' | 'edit'>('create')
const editing_id = ref<number | null>(null)
const saving = ref(false)

const form = reactive<ModelCreateRequest & { is_active: boolean }>({
  api_key_id: 0,
  model_name: '',
  display_name: '',
  base_url: '',
  context_window: 128000,
  supports_vision: false,
  enable_thinking: false,
  thinking_mode: 'none',
  thinking_levels: [],
  thinking_budget_max: null,
  is_active: true,
  sort_order: 0
})

/** 上下文窗口预设（主流 Agent 常见档位） */
const CONTEXT_PRESETS = [
  { label: '128K', value: 128_000 },
  { label: '200K', value: 200_000 },
  { label: '300K', value: 300_000 },
  { label: '600K', value: 600_000 },
  { label: '1M', value: 1_000_000 },
  { label: '2M', value: 2_000_000 }
]

/** 全部可配档位（顺序即 UI 顺序） */
const ALL_LEVELS: ThinkingLevel[] = ['off', 'low', 'medium', 'high', 'xhigh']

/** 思考形态选项 */
const THINKING_MODES = [
  { value: 'none', label: '不开启思考' },
  { value: 'enable_thinking', label: 'enable_thinking（通义/DeepSeek）' },
  { value: 'thinking_budget', label: 'thinking_budget（Claude/Gemini 风格）' },
  { value: 'reasoning_effort', label: 'reasoning_effort（OpenAI o 系）' }
]

/** 开关与形态联动：开启思考但形态为 none 时自动选 enable_thinking */
watch(
  () => form.enable_thinking,
  (on) => {
    if (on && form.thinking_mode === 'none') {
      form.thinking_mode = 'enable_thinking'
      if (!(form.thinking_levels ?? []).length) {
        form.thinking_levels = ['low', 'medium', 'high', 'xhigh']
      }
    }
    if (!on) {
      form.thinking_mode = 'none'
    }
  }
)

/** 形态切换时补默认档位（用户可再改） */
function on_thinking_mode_change(mode: ModelItem['thinking_mode']): void {
  if (mode === 'none') {
    form.thinking_levels = []
    form.enable_thinking = false
    return
  }
  form.enable_thinking = true
  if (!(form.thinking_levels ?? []).length) {
    form.thinking_levels =
      mode === 'reasoning_effort'
        ? ['low', 'medium', 'high']
        : ['low', 'medium', 'high', 'xhigh']
  }
}

/** 行数（真实接口返回，不做本地假数据） */
const row_count = computed(() => models.value.length)

/** Key 别名映射（列表展示归属） */
const key_alias_map = computed<Record<number, string>>(() => {
  const map: Record<number, string> = {}
  for (const key of api_keys.value) map[key.id] = key.alias
  return map
})

/** Key 下拉选项（仅启用项；停用 Key 不再允许新增模型） */
const key_options = computed(() =>
  api_keys.value
    .filter((key) => key.is_active)
    .map((key) => ({ label: `${key.alias}（${key.key_mask}）`, value: key.id }))
)

onMounted(() => {
  void load_all()
})

async function load_all(): Promise<void> {
  error.value = ''
  loading.value = true
  const [models_result, keys_result] = await Promise.allSettled([listModels(true), listApiKeys()])
  if (models_result.status === 'fulfilled') {
    models.value = models_result.value
  } else {
    error.value =
      models_result.reason instanceof Error ? models_result.reason.message : '加载模型列表失败'
  }
  api_keys.value = keys_result.status === 'fulfilled' ? keys_result.value : []
  loading.value = false
}

function key_alias(api_key_id: number): string {
  return key_alias_map.value[api_key_id] || `Key #${api_key_id}`
}

function reset_form(): void {
  form.api_key_id = key_options.value[0]?.value ?? 0
  form.model_name = ''
  form.display_name = ''
  form.base_url = ''
  form.context_window = 128000
  form.supports_vision = false
  form.enable_thinking = false
  form.thinking_mode = 'none'
  form.thinking_levels = []
  form.thinking_budget_max = null
  form.is_active = true
  form.sort_order = 0
}

function open_create(): void {
  mode.value = 'create'
  editing_id.value = null
  reset_form()
  dialog_visible.value = true
}

function open_edit(row: ModelItem): void {
  mode.value = 'edit'
  editing_id.value = row.id
  form.api_key_id = row.api_key_id
  form.model_name = row.model_name
  form.display_name = row.display_name
  form.base_url = row.base_url ?? ''
  form.context_window = row.context_window ?? 128000
  form.supports_vision = row.supports_vision
  form.enable_thinking = row.enable_thinking
  form.thinking_mode = row.thinking_mode ?? 'none'
  form.thinking_levels = [...(row.thinking_levels ?? [])]
  form.thinking_budget_max = row.thinking_budget_max ?? null
  form.is_active = row.is_active
  form.sort_order = row.sort_order
  dialog_visible.value = true
}

async function handle_save(): Promise<void> {
  if (mode.value === 'create') {
    if (!form.api_key_id) {
      ElMessage.warning('请选择归属的 API Key')
      return
    }
    if (!form.model_name.trim() || !form.display_name.trim()) {
      ElMessage.warning('模型名与展示名不能为空')
      return
    }
    if (form.thinking_mode !== 'none' && !(form.thinking_levels ?? []).length) {
      ElMessage.warning('请至少勾选一个思考档位（不需要调档可选择「不开启思考」）')
      return
    }
    const payload: ModelCreateRequest = {
      api_key_id: form.api_key_id,
      model_name: form.model_name.trim(),
      display_name: form.display_name.trim(),
      context_window: form.context_window,
      supports_vision: form.supports_vision,
      enable_thinking: form.enable_thinking,
      thinking_mode: form.thinking_mode,
      thinking_levels: form.thinking_levels ?? [],
      thinking_budget_max: form.thinking_budget_max,
      is_active: form.is_active,
      sort_order: form.sort_order
    }
    const base_url = (form.base_url ?? '').trim()
    if (base_url) payload.base_url = base_url
    saving.value = true
    try {
      await createModel(payload)
      ElMessage.success('模型已添加')
      dialog_visible.value = false
      await load_all()
    } catch (err) {
      ElMessage.error(err instanceof ApiError ? err.message : '添加模型失败')
    } finally {
      saving.value = false
    }
    return
  }

  if (editing_id.value == null) return
  if (!form.display_name.trim()) {
    ElMessage.warning('展示名不能为空')
    return
  }
  if (form.thinking_mode !== 'none' && !(form.thinking_levels ?? []).length) {
    ElMessage.warning('请至少勾选一个思考档位（不需要调档可选择「不开启思考」）')
    return
  }
  const payload: ModelUpdateRequest = {
    display_name: form.display_name.trim(),
    context_window: form.context_window,
    supports_vision: form.supports_vision,
    enable_thinking: form.enable_thinking,
    thinking_mode: form.thinking_mode,
    thinking_levels: form.thinking_levels ?? [],
    thinking_budget_max: form.thinking_budget_max,
    is_active: form.is_active,
    sort_order: form.sort_order
  }
  const base_url = (form.base_url ?? '').trim()
  // 显式空串 → 清空自定义 URL（继承 Key）；有值 → 提交新值
  payload.base_url = base_url
  saving.value = true
  try {
    await updateModel(editing_id.value, payload)
    ElMessage.success('模型已更新')
    dialog_visible.value = false
    await load_all()
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : '更新模型失败')
  } finally {
    saving.value = false
  }
}

async function handle_toggle(row: ModelItem): Promise<void> {
  try {
    await updateModel(row.id, { is_active: !row.is_active })
    ElMessage.success(row.is_active ? '已停用' : '已启用')
    await load_all()
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : '操作失败')
  }
}

async function handle_delete(row: ModelItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除模型「${row.display_name}」后不可恢复；被 Agent 引用时需先更换模型。确定删除？`,
      '删除模型',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    await deleteModel(row.id)
    ElMessage.success('已删除')
    await load_all()
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : '删除失败')
  }
}
</script>

<template>
  <div class="verbot-page mdl">
    <PageHeader
      title="模型管理"
      :desc="`共 ${row_count} 个模型 · 一把 API Key 可添加多个模型，智能体创建与聊天输入条从已启用模型中选择`"
    >
      <button class="btn btn-primary pg-btn" type="button" @click="open_create">
        + 添加模型
      </button>
      <button class="btn btn-ghost pg-btn" type="button" :disabled="loading" @click="load_all">
        刷新
      </button>
    </PageHeader>

    <p v-if="error" class="mdl-error" role="status">{{ error }}</p>

    <Skeleton v-if="loading && !models.length" type="cards" :rows="3" />
    <EmptyState
      v-else-if="!models.length"
      mark="▤"
      title="还没有添加模型"
      desc="先到「个人中心 → 安全 → API Key 管理」添加一把 Key，再回来添加模型"
    >
      <button class="btn btn-ghost" type="button" @click="open_create">添加第一个模型</button>
    </EmptyState>

    <div v-else class="mdl-table" role="table" aria-label="模型列表">
      <div class="mdl-row mdl-row--head" role="row">
        <span role="columnheader">模型</span>
        <span role="columnheader">服务商 / 归属 Key</span>
        <span role="columnheader">能力</span>
        <span role="columnheader">状态</span>
        <span role="columnheader" class="mdl-col-acts">操作</span>
      </div>

      <div
        v-for="row in models"
        :key="row.id"
        class="mdl-row"
        :class="{ 'is-off': !row.is_active }"
        role="row"
      >
        <span class="mdl-model" role="cell">
          <b class="mdl-model__name">{{ row.display_name }}</b>
          <code class="mdl-model__code">{{ row.model_name }}</code>
        </span>
        <span class="mdl-provider" role="cell">
          <span class="mdl-tag">{{ row.provider }}</span>
          <span class="mdl-key">{{ key_alias(row.api_key_id) }}</span>
        </span>
        <span class="mdl-caps" role="cell">
          <span class="mdl-cap is-muted">{{ Math.round((row.context_window || 0) / 1000) }}K</span>
          <span v-if="row.supports_vision" class="mdl-cap">视觉</span>
          <span v-if="row.enable_thinking" class="mdl-cap">
            思考{{ row.thinking_levels?.length ? `·${row.thinking_levels.length}档` : '' }}
          </span>
          <span v-if="!row.supports_vision && !row.enable_thinking" class="mdl-cap is-muted">
            通用
          </span>
        </span>
        <span class="mdl-state" :class="row.is_active ? 'is-on' : 'is-off'" role="cell">
          {{ row.is_active ? '启用' : '停用' }}
        </span>
        <span class="mdl-acts" role="cell">
          <button class="btn btn-ghost btn-sm" type="button" @click="open_edit(row)">编辑</button>
          <button class="btn btn-ghost btn-sm" type="button" @click="handle_toggle(row)">
            {{ row.is_active ? '停用' : '启用' }}
          </button>
          <button class="btn btn-ghost btn-sm is-danger" type="button" @click="handle_delete(row)">
            删除
          </button>
        </span>
      </div>
    </div>

    <p class="mdl-note">
      Base URL 留空表示继承归属 API Key；「透传思考模式」开启后，聊天与推理档都会把
      模型的思考内容透传给思考链（未开启时聊天档保持关闭）。
    </p>

    <el-dialog
      v-model="dialog_visible"
      :title="mode === 'edit' ? '编辑模型' : '添加模型'"
      width="520px"
    >
      <el-form label-position="top">
        <el-form-item v-if="mode === 'create'" label="归属 API Key">
          <el-select v-model="form.api_key_id" placeholder="选择 API Key" style="width: 100%">
            <el-option
              v-for="option in key_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-else label="归属 API Key / 模型名（建后不可改）">
          <span class="mdl-readonly">
            {{ key_alias(form.api_key_id) }} · <code>{{ form.model_name }}</code>
          </span>
        </el-form-item>

        <el-form-item v-if="mode === 'create'" label="模型名（传给 LLM 的真实名称）">
          <el-input v-model="form.model_name" maxlength="100" show-word-limit placeholder="如 qwen3.8-flash" />
        </el-form-item>
        <el-form-item label="展示名（界面显示）">
          <el-input v-model="form.display_name" maxlength="50" show-word-limit placeholder="如 通义千问 Flash" />
        </el-form-item>
        <el-form-item label="自定义 Base URL（可选，留空继承 Key）">
          <el-input v-model="form.base_url" maxlength="200" show-word-limit placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1" />
        </el-form-item>

        <el-form-item label="上下文窗口（token，会话滑杆上限）">
          <div class="mdl-ctx">
            <el-input-number
              v-model="form.context_window"
              :min="1000"
              :max="4000000"
              :step="1000"
              controls-position="right"
            />
            <div class="mdl-ctx__presets">
              <el-button
                v-for="preset in CONTEXT_PRESETS"
                :key="preset.value"
                size="small"
                text
                @click="form.context_window = preset.value"
              >
                {{ preset.label }}
              </el-button>
            </div>
          </div>
        </el-form-item>

        <el-form-item label="思考参数形态">
          <el-select
            v-model="form.thinking_mode"
            placeholder="选择厂商参数形态"
            @change="on_thinking_mode_change"
          >
            <el-option v-for="m in THINKING_MODES" :key="m.value" :label="m.label" :value="m.value" />
          </el-select>
        </el-form-item>

        <el-form-item label="支持的思考档位（前端只渲染勾选项）">
          <el-checkbox-group
            v-model="form.thinking_levels"
            :disabled="form.thinking_mode === 'none'"
          >
            <el-checkbox v-for="level in ALL_LEVELS" :key="level" :value="level">
              {{ THINKING_LEVEL_LABELS[level] }}
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>

        <el-form-item
          v-if="form.thinking_mode === 'thinking_budget'"
          label="「极高」档思考预算上限（token，可选）"
        >
          <el-input-number
            v-model="form.thinking_budget_max"
            :min="0"
            :max="200000"
            :step="1024"
            controls-position="right"
          />
        </el-form-item>

        <div class="mdl-switches">
          <label class="mdl-switch">
            <SwitchHost v-model="form.supports_vision" />
            <span>支持图像输入（vision 档可用）</span>
          </label>
          <label class="mdl-switch">
            <SwitchHost v-model="form.enable_thinking" />
            <span>透传思考模式（聊天/推理；会增加延迟）</span>
          </label>
          <label class="mdl-switch">
            <SwitchHost v-model="form.is_active" />
            <span>启用（停用后不可被智能体选择）</span>
          </label>
          <label class="mdl-switch">
            <span class="mdl-switch__label">输入条排序（小在前）</span>
            <el-input-number v-model="form.sort_order" :min="0" :max="9999" size="small" />
          </label>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="dialog_visible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="handle_save">
          {{ mode === 'edit' ? '保存' : '添加' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.mdl-error {
  margin: 0 0 12px;
  padding: 8px 12px;
  border: 1px solid var(--st-error);
  border-radius: var(--radius-md);
  background: var(--st-error-tint);
  font-size: 13px;
  color: var(--st-error);
}

.mdl-ctx {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 100%;
}
.mdl-ctx__presets {
  display: flex;
  flex-wrap: wrap;
  gap: 0;
}

/* 表格：五列网格（模型 / 服务商 / 能力 / 状态 / 操作），行高 56px */
.mdl-table {
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  overflow: hidden;
  background: var(--surface);
}
.mdl-row {
  display: grid;
  grid-template-columns: minmax(180px, 1.4fr) minmax(150px, 1.1fr) minmax(110px, 0.8fr) 72px minmax(180px, 0.9fr);
  align-items: center;
  gap: 12px;
  min-height: 56px;
  padding: 8px 16px;
  border-top: 1px solid var(--border);
}
.mdl-row--head {
  min-height: 40px;
  border-top: none;
  background: var(--surface-2);
  font-size: 12px;
  font-weight: var(--fw-medium);
  color: var(--text-3);
}
.mdl-row.is-off .mdl-model__name,
.mdl-row.is-off .mdl-model__code {
  opacity: 0.6;
}
.mdl-col-acts {
  text-align: right;
}
.mdl-model {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.mdl-model__name {
  font-size: 14px;
  font-weight: var(--fw-medium);
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.mdl-model__code {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-3);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.mdl-provider {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.mdl-tag {
  display: inline-flex;
  align-items: center;
  align-self: flex-start;
  height: 20px;
  padding: 0 8px;
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  font-size: 12px;
  color: var(--text-2);
  white-space: nowrap;
}
.mdl-key {
  font-size: 12px;
  color: var(--text-3);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.mdl-caps {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
.mdl-cap {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 8px;
  border-radius: var(--radius-pill);
  background: var(--accent-tint);
  font-size: 12px;
  color: var(--text-2);
  white-space: nowrap;
}
.mdl-cap.is-muted {
  background: var(--surface-2);
  color: var(--text-3);
}
.mdl-state {
  font-size: 13px;
  font-weight: var(--fw-medium);
  white-space: nowrap;
}
.mdl-state.is-on {
  color: var(--st-done);
}
.mdl-state.is-off {
  color: var(--text-3);
}
.mdl-acts {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
}
.mdl-acts .is-danger {
  color: var(--st-error);
}
.mdl-note {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3);
}
.mdl-readonly {
  font-size: 13px;
  color: var(--text-2);
}
.mdl-readonly code {
  font-family: var(--font-mono);
}
.mdl-switches {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-top: 4px;
}
.mdl-switch {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 13px;
  color: var(--text-2);
}
.mdl-switch__label {
  font-size: 13px;
  color: var(--text-2);
}

.btn-sm {
  height: 28px;
  padding: 0 10px;
  font-size: 12px;
}

@media (max-width: 900px) {
  .mdl-row {
    grid-template-columns: minmax(140px, 1.4fr) minmax(120px, 1fr) 64px;
    grid-template-areas:
      'model provider state'
      'caps acts acts';
    row-gap: 8px;
  }
  .mdl-row--head {
    display: none;
  }
  .mdl-model {
    grid-area: model;
  }
  .mdl-provider {
    grid-area: provider;
  }
  .mdl-caps {
    grid-area: caps;
  }
  .mdl-state {
    grid-area: state;
  }
  .mdl-acts {
    grid-area: acts;
  }
}
</style>

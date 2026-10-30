<script setup lang="ts">
/**
 * 本文件用途：工作区路径选择器（目录树弹窗）。
 *
 * 背景（为什么需要它）：
 *   浏览器安全模型下 `showDirectoryPicker()` 只返回文件夹**名称**，拿不到绝对路径，
 *   而后端 `workspace_path` 必须是绝对路径。故改由后端 `GET /api/v1/files/browse`
 *   列本机目录（仅子目录），前端逐级点选即可得到绝对路径。
 *
 * 依据契约：contracts/openapi/java-api.yaml#FileBrowseData（十七、文件接口）
 * 真实性约束：
 *   - 目录列表全部来自真实接口，不造数；
 *   - 加载中/失败/空目录均有可见状态，不静默吞错。
 */
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { browseDirectory, type FileBrowseEntry } from '@/api/file'
import { useImeEnter } from '@/composables/useImeEnter'

const props = defineProps<{
  /** 弹窗显隐 */
  modelValue: boolean
  /** 初始路径（可为空 → 从根列表开始） */
  initialPath?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  /** 用户确认选择，回传绝对路径 */
  select: [path: string]
}>()

/** 中文选字安全：路径里打中文时回车不该跳转 */
const ime = useImeEnter()

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value)
})

/* ---------------------------------- state --------------------------------- */
const loading = ref(false)
const error_message = ref('')
const current_path = ref('')
const parent_path = ref<string | null>(null)
const entries = ref<FileBrowseEntry[]>([])
const truncated = ref(false)
/** 手动输入跳转（粘贴路径比逐级点更快） */
const manual_path = ref('')

/* -------------------------------- 数据加载 -------------------------------- */

/** 拉取指定目录（空 → 根列表） */
async function load(path?: string): Promise<void> {
  loading.value = true
  error_message.value = ''
  try {
    const data = await browseDirectory(path || undefined)
    current_path.value = data.current_path
    // 后端 non_null 配置下 parent_path 可能缺省，统一归一为 null
    parent_path.value = data.parent_path ?? null
    entries.value = data.entries
    truncated.value = Boolean(data.truncated)
    manual_path.value = data.current_path
  } catch (error) {
    error_message.value = error instanceof Error ? error.message : '目录加载失败'
    entries.value = []
  } finally {
    loading.value = false
  }
}

/** 进入子目录 */
function enter(entry: FileBrowseEntry): void {
  void load(entry.path)
}

/** 返回上一级 */
function go_parent(): void {
  if (parent_path.value) {
    void load(parent_path.value)
  } else {
    void load()
  }
}

/** 手动输入路径跳转 */
function jump_manual(): void {
  const target = manual_path.value.trim()
  if (!target) {
    void load()
    return
  }
  void load(target)
}

/** 中文选字安全：选字中的 Enter 不算跳转 */
function on_manual_keydown(event: Event | KeyboardEvent): void {
  if (!(event instanceof KeyboardEvent)) return
  if (event.key !== 'Enter' || ime.is_ime_busy(event)) return
  jump_manual()
}

/** 确认选择当前目录 */
function confirm_select(): void {
  if (!current_path.value) {
    ElMessage.warning('请先进入一个具体目录再选择')
    return
  }
  emit('select', current_path.value)
  visible.value = false
}

/* -------------------------------- 生命周期 -------------------------------- */

// 打开时按初始路径加载；初始路径为空则列根
watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      void load(props.initialPath?.trim() || undefined)
    }
  }
)
</script>

<template>
  <el-dialog
    v-model="visible"
    title="选择工作区目录"
    width="620px"
    append-to-body
    destroy-on-close
  >
    <div class="wp">
      <!-- 路径栏：上一级 + 当前路径 -->
      <div class="wp__bar">
        <button type="button" class="wp__up" title="上一级" @click="go_parent">↑</button>
        <span class="wp__path mono" :title="current_path || '根目录'">
          {{ current_path || '（根目录 · 请选择盘符或目录）' }}
        </span>
      </div>

      <!-- 手动输入跳转 -->
      <div class="wp__manual" @compositionend="ime.on_composition_end">
        <el-input
          v-model="manual_path"
          size="small"
          placeholder="粘贴绝对路径后回车跳转，如 C:/Users/xxx/project"
          @keydown="on_manual_keydown"
        />
        <el-button size="small" @click="jump_manual">跳转</el-button>
      </div>

      <!-- 目录列表 -->
      <div class="wp__list">
        <div v-if="loading" class="wp__hint">加载中…</div>
        <div v-else-if="error_message" class="wp__hint wp__hint--err">{{ error_message }}</div>
        <div v-else-if="!entries.length" class="wp__hint">该目录下没有子目录</div>
        <button
          v-for="entry in entries"
          :key="entry.path"
          type="button"
          class="wp__item"
          :title="entry.path"
          @click="enter(entry)"
        >
          <span class="wp__icon">{{ entry.is_drive ? '💽' : '📁' }}</span>
          <span class="wp__name">{{ entry.name }}</span>
        </button>
        <div v-if="truncated" class="wp__hint">目录过多，仅显示前 500 项</div>
      </div>
    </div>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :disabled="!current_path" @click="confirm_select">
        选择此目录
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.wp {
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
}

.wp__bar {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}

.wp__up {
  flex: 0 0 auto;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-2);
  cursor: pointer;
  line-height: 1;
}
.wp__up:hover {
  background: var(--surface-3);
}

.wp__path {
  flex: 1 1 auto;
  font-size: var(--fs-xs);
  color: var(--text-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.wp__manual {
  display: flex;
  gap: var(--sp-2);
}

/* 目录视口：对话框本体已是 surface，这里下沉一档做"井"，不描边。
   滚动条留位固定，条目增减时左边缘不跳。 */
.wp__list {
  height: 320px;
  overflow-y: auto;
  scrollbar-gutter: stable;
  border-radius: var(--radius-lg);
  padding: var(--sp-2);
  background: var(--surface-2);
}

.wp__item {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  width: 100%;
  text-align: left;
  padding: var(--sp-2) var(--sp-3);
  /* 同心圆角：外 12 - 列表井 padding 8 = 4 */
  border-radius: var(--radius-xs);
  color: var(--text);
  font-size: var(--fs-sm);
  cursor: pointer;
  border: none;
  background: transparent;
}
.wp__item:hover {
  background: var(--surface-3);
}

.wp__icon {
  flex: 0 0 auto;
  font-size: var(--fs-base);
}

.wp__name {
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.wp__hint {
  padding: var(--sp-3);
  font-size: var(--fs-xs);
  color: var(--text-3);
  text-align: center;
}
.wp__hint--err {
  color: var(--st-error);
}
</style>

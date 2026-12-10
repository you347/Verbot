<script setup lang="ts">
/**
 * 只读终端标签：在 Docker 执行沙箱内运行 shell 命令。
 *
 * 安全口径（不隐藏）：工作区只读挂载，命令不能修改工作区文件；
 * 输出有 20k 字符上限，超时最长 120 秒。执行环境不可用时如实报错。
 */
import { nextTick, ref } from 'vue'
import { execTerminal, type TerminalExecResult } from '@/api/integration'

const props = defineProps<{
  task_id: number
}>()

interface Entry {
  command: string
  result: TerminalExecResult | null
  error: string
}

const command = ref('')
const entries = ref<Entry[]>([])
const running = ref(false)
const stream_ref = ref<HTMLElement | null>(null)

async function scroll_bottom(): Promise<void> {
  await nextTick()
  if (stream_ref.value) {
    stream_ref.value.scrollTop = stream_ref.value.scrollHeight
  }
}

async function run(): Promise<void> {
  const text = command.value.trim()
  if (!text || running.value) return
  running.value = true
  command.value = ''
  const entry: Entry = { command: text, result: null, error: '' }
  entries.value.push(entry)
  void scroll_bottom()
  try {
    entry.result = await execTerminal(props.task_id, text, 30)
  } catch (e) {
    entry.error = e instanceof Error ? e.message : '执行失败'
  } finally {
    running.value = false
    void scroll_bottom()
  }
}

function fmt_duration(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${ms}ms`
}
</script>

<template>
  <div class="tm">
    <div class="tm__bar">
      <span class="tm__title">终端</span>
      <span class="tm__badge">只读沙箱</span>
      <span class="tm__hint">工作区只读 · 最长 30 秒</span>
      <button type="button" class="tm__btn" :disabled="running" @click="entries = []">清空</button>
    </div>

    <div ref="stream_ref" class="tm__stream">
      <p v-if="!entries.length" class="tm__empty">
        命令在 Docker 沙箱中执行，工作区以只读方式挂载（不能修改文件）。
      </p>
      <div v-for="(entry, index) in entries" :key="index" class="tm__entry">
        <div class="tm__cmd"><span class="tm__prompt">$</span>{{ entry.command }}</div>
        <div v-if="entry.error" class="tm__err">{{ entry.error }}</div>
        <template v-else-if="entry.result">
          <pre v-if="entry.result.stdout" class="tm__out">{{ entry.result.stdout }}</pre>
          <pre v-if="entry.result.stderr" class="tm__err-pre">{{ entry.result.stderr }}</pre>
          <p v-if="entry.result.timed_out" class="tm__err">执行超时，已强制终止。</p>
          <p class="tm__meta">
            exit {{ entry.result.exit_code }} · {{ fmt_duration(entry.result.elapsed_ms) }}
            <template v-if="entry.result.truncated"> · 输出已截断</template>
          </p>
        </template>
        <p v-else class="tm__meta">执行中…</p>
      </div>
    </div>

    <div class="tm__composer">
      <span class="tm__prompt tm__prompt--input">$</span>
      <input
        v-model="command"
        class="tm__input"
        type="text"
        placeholder="输入命令后回车（如 ls -la）"
        spellcheck="false"
        :disabled="running"
        @keydown.enter.prevent="run"
      />
      <button type="button" class="tm__run" :disabled="running || !command.trim()" @click="run">
        {{ running ? '执行中…' : '运行' }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.tm {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--surface-2, #2b2b2b);
}

.tm__bar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.tm__title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.tm__badge {
  padding: 0 6px;
  border-radius: 4px;
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  font-size: 10px;
  line-height: 17px;
  color: var(--st-waiting, #e3a72f);
}

.tm__hint {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.tm__btn {
  flex: none;
  height: 22px;
  padding: 0 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 999px;
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
}

.tm__stream {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 8px 10px;
  font-family: var(--font-mono, ui-monospace, Consolas, monospace);
  font-size: 12px;
  line-height: 1.6;
}

.tm__empty {
  margin: 0;
  padding: 16px 4px;
  font-family: inherit;
  font-size: 12px;
  line-height: 1.7;
  color: var(--text-3, #9b9b9b);
}

.tm__entry {
  margin-bottom: 10px;
}

.tm__cmd {
  color: var(--text, #ececec);
  white-space: pre-wrap;
  word-break: break-all;
}

.tm__prompt {
  margin-right: 6px;
  color: var(--st-running, #2fd08a);
}

.tm__out {
  margin: 4px 0 0;
  color: var(--text-2, #b4b4b4);
  white-space: pre-wrap;
  word-break: break-word;
}

.tm__err-pre {
  margin: 4px 0 0;
  color: var(--st-error, #ff5a47);
  white-space: pre-wrap;
  word-break: break-word;
}

.tm__err {
  margin: 4px 0 0;
  color: var(--st-error, #ff5a47);
}

.tm__meta {
  margin: 3px 0 0;
  font-size: 10px;
  color: var(--text-3, #9b9b9b);
}

.tm__composer {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.tm__prompt--input {
  flex: none;
}

.tm__input {
  flex: 1;
  min-width: 0;
  height: 28px;
  padding: 0 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 6px;
  background: var(--bg, #212121);
  font-family: var(--font-mono, ui-monospace, Consolas, monospace);
  font-size: 12px;
  color: var(--text, #ececec);
  outline: none;
}

.tm__input:focus {
  border-color: var(--accent, #4f7cff);
}

.tm__run {
  flex: none;
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: 6px;
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.tm__run:hover:not(:disabled) {
  color: var(--text, #ececec);
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
}
</style>

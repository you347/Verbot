<script setup lang="ts">
/**
 * 内嵌浏览器标签：地址栏 + iframe。
 *
 * 说明：目标站点若设置 X-Frame-Options / CSP frame-ancestors 会拒绝嵌入，
 * 此时页面留白属于站点策略，不改写、不伪造内容；可点「外部打开」用独立窗口查看。
 */
import { ref } from 'vue'

const props = defineProps<{
  initial_url?: string
}>()

const emit = defineEmits<{
  'external-open': [url: string]
}>()

const url = ref(props.initial_url || '')
const input = ref(props.initial_url || '')
const key = ref(0)
const history = ref<string[]>([])
const history_index = ref(-1)

function normalize(raw: string): string | null {
  const text = raw.trim()
  if (!text) return null
  if (/^https?:\/\//i.test(text)) return text
  if (/^[a-z][a-z0-9+.-]*:/i.test(text)) return null
  if (/^(localhost|127\.0\.0\.1)(:\d+)?(\/|$)/i.test(text)) return `http://${text}`
  return `https://${text}`
}

function go(raw = input.value): void {
  const target = normalize(raw)
  if (!target) return
  url.value = target
  input.value = target
  history.value = history.value.slice(0, history_index.value + 1)
  history.value.push(target)
  history_index.value = history.value.length - 1
  key.value += 1
}

function back(): void {
  if (history_index.value <= 0) return
  history_index.value -= 1
  url.value = history.value[history_index.value]
  input.value = url.value
  key.value += 1
}

function forward(): void {
  if (history_index.value >= history.value.length - 1) return
  history_index.value += 1
  url.value = history.value[history_index.value]
  input.value = url.value
  key.value += 1
}

function reload(): void {
  key.value += 1
}

const QUICK_LINKS = [
  { label: 'Bing', url: 'https://www.bing.com' },
  { label: 'Python 接口文档', url: 'http://localhost:8000/docs' },
  { label: '本地前端', url: 'http://localhost:5175' }
]
</script>

<template>
  <div class="bt">
    <div class="bt__bar">
      <button type="button" class="bt__icon" title="后退" :disabled="history_index <= 0" @click="back">‹</button>
      <button
        type="button"
        class="bt__icon"
        title="前进"
        :disabled="history_index >= history.length - 1"
        @click="forward"
      >›</button>
      <button type="button" class="bt__icon" title="刷新" :disabled="!url" @click="reload">⟳</button>
      <input
        v-model="input"
        class="bt__input"
        type="text"
        placeholder="输入网址，如 example.com"
        spellcheck="false"
        @keydown.enter.prevent="go()"
      />
      <button type="button" class="bt__go" :disabled="!input.trim()" @click="go()">打开</button>
      <button type="button" class="bt__icon" title="在外部窗口打开" :disabled="!url" @click="emit('external-open', url)">↗</button>
    </div>

    <div v-if="!url" class="bt__empty">
      <p class="bt__empty-title">从这里开始浏览</p>
      <p class="bt__hint">输入网址后回车；被站点策略拒绝嵌入时，可点右上角「↗」在独立窗口打开。</p>
      <div class="bt__quick">
        <button
          v-for="link in QUICK_LINKS"
          :key="link.url"
          type="button"
          class="bt__chip"
          @click="go(link.url)"
        >{{ link.label }}</button>
      </div>
    </div>
    <iframe v-else :key="key" class="bt__frame" :src="url" title="内嵌浏览器" />
  </div>
</template>

<style scoped>
.bt {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.bt__bar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 8px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.bt__icon {
  flex: none;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text-3, #9b9b9b);
  font-size: 14px;
  cursor: pointer;
}

.bt__icon:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.bt__icon:disabled {
  opacity: 0.4;
  cursor: default;
}

.bt__input {
  flex: 1;
  min-width: 0;
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 999px;
  background: var(--surface-2, #2b2b2b);
  font-family: inherit;
  font-size: 12px;
  color: var(--text, #ececec);
  outline: none;
}

.bt__input:focus {
  border-color: var(--accent, #4f7cff);
}

.bt__go {
  flex: none;
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: 999px;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.bt__go:hover:not(:disabled) {
  color: var(--text, #ececec);
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
}

.bt__frame {
  flex: 1;
  width: 100%;
  min-height: 0;
  border: 0;
  background: #fff;
}

.bt__empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 24px;
  text-align: center;
}

.bt__empty-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.bt__hint {
  margin: 0;
  max-width: 300px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3, #9b9b9b);
}

.bt__quick {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 6px;
  margin-top: 6px;
}

.bt__chip {
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 999px;
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.bt__chip:hover {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.16));
  color: var(--text, #ececec);
}
</style>

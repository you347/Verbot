<script setup lang="ts">
/**
 * 本文件用途：外观与字体设置（P4）。
 * 依据：需求「字体优化，加入字体可局部和全局编辑的设置；设置页左侧导航右侧内容」。
 * 说明：四类作用域各自可调字体族与字号；修改即时写入 CSS 变量并持久化到 localStorage。
 */
import { computed } from 'vue'
import { ElMessage } from '@/ui/message'
import { DEFAULT_FONTS, useUiStore } from '@/stores/ui'
import AppIcon from '@/components/shell/AppIcon.vue'

const ui = useUiStore()

/** 可选字体族：默认走 beUI 字体层（Inter Variable），其余为系统中文字体回退 */
const FAMILY_OPTIONS = [
  {
    label: 'Inter（beUI 默认）',
    value: "'Inter Variable', 'Microsoft YaHei', 'PingFang SC', 'Noto Sans SC', system-ui, sans-serif"
  },
  {
    label: 'Plus Jakarta Sans（标题字体）',
    value: "'Plus Jakarta Sans Variable', 'Inter Variable', 'Microsoft YaHei', 'PingFang SC', system-ui, sans-serif"
  },
  {
    label: '系统无衬线',
    value: "system-ui, -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif"
  },
  { label: '微软雅黑', value: "'Microsoft YaHei', 'PingFang SC', sans-serif" },
  { label: '苹方 / 思源黑体', value: "'PingFang SC', 'Noto Sans SC', 'Microsoft YaHei', sans-serif" },
  { label: '等宽（JetBrains Mono）', value: "'JetBrains Mono Variable', ui-monospace, 'Cascadia Mono', monospace" }
]

const CODE_FAMILY_OPTIONS = [
  {
    label: 'JetBrains Mono（beUI 默认）',
    value: "'JetBrains Mono Variable', ui-monospace, 'Cascadia Mono', monospace"
  },
  { label: 'Cascadia Code', value: "'Cascadia Code', 'Cascadia Mono', ui-monospace, monospace" },
  { label: 'Consolas', value: "Consolas, 'Courier New', monospace" },
  { label: '系统等宽', value: 'ui-monospace, monospace' }
]

const preview_style = computed(() => ({
  fontFamily: ui.fonts.chat_family,
  fontSize: `${ui.fonts.chat_size}px`
}))
const preview_code_style = computed(() => ({
  fontFamily: ui.fonts.code_family,
  fontSize: `${ui.fonts.code_size}px`
}))

function set_theme(theme: 'dark' | 'light'): void {
  if (ui.theme !== theme) ui.toggleTheme()
}

function reset_fonts(): void {
  ui.resetFonts()
  ElMessage.success('字体设置已恢复默认')
}

function reset_all(): void {
  ui.resetFonts()
  ui.setSidebarWidth(208)
  ElMessage.success('外观设置已恢复默认')
}
</script>

<template>
  <div class="verbot-page appearance">
    <header class="appearance__head">
      <h1>外观与字体</h1>
      <p>主题、界面字体、对话正文、代码块与侧栏字号；修改即时生效。</p>
    </header>

    <section class="card">
      <h2>主题</h2>
      <div class="theme-row">
        <button
          type="button"
          class="theme-card"
          :class="{ 'is-on': ui.theme === 'dark' }"
          @click="set_theme('dark')"
        >
          <AppIcon name="moon" :size="18" />
          <span>深色</span>
        </button>
        <button
          type="button"
          class="theme-card"
          :class="{ 'is-on': ui.theme === 'light' }"
          @click="set_theme('light')"
        >
          <AppIcon name="sun" :size="18" />
          <span>浅色</span>
        </button>
        <div class="theme-lang">
          <span class="theme-lang__label">语言</span>
          <span class="theme-lang__value">简体中文</span>
          <span class="theme-lang__hint">当前仅提供简体中文</span>
        </div>
      </div>
    </section>

    <section class="card">
      <h2>界面字体</h2>
      <div class="field">
        <label>字体族</label>
        <el-select
          :model-value="ui.fonts.ui_family"
          @update:model-value="ui.updateFonts({ ui_family: $event })"
        >
          <el-option v-for="f in FAMILY_OPTIONS" :key="f.value" :label="f.label" :value="f.value" />
        </el-select>
      </div>
      <div class="field">
        <label>基础字号</label>
        <el-slider
          :model-value="ui.fonts.ui_size"
          :min="12"
          :max="18"
          :step="1"
          show-input
          @update:model-value="(value) => ui.updateFonts({ ui_size: Number(Array.isArray(value) ? value[0] : value) })"
        />
      </div>
    </section>

    <section class="card">
      <h2>对话正文</h2>
      <div class="field">
        <label>字体族</label>
        <el-select
          :model-value="ui.fonts.chat_family"
          @update:model-value="ui.updateFonts({ chat_family: $event })"
        >
          <el-option v-for="f in FAMILY_OPTIONS" :key="f.value" :label="f.label" :value="f.value" />
        </el-select>
      </div>
      <div class="field">
        <label>字号</label>
        <el-slider
          :model-value="ui.fonts.chat_size"
          :min="12"
          :max="20"
          :step="1"
          show-input
          @update:model-value="(value) => ui.updateFonts({ chat_size: Number(Array.isArray(value) ? value[0] : value) })"
        />
      </div>
    </section>

    <section class="card">
      <h2>代码块 / 等宽</h2>
      <div class="field">
        <label>字体族</label>
        <el-select
          :model-value="ui.fonts.code_family"
          @update:model-value="ui.updateFonts({ code_family: $event })"
        >
          <el-option
            v-for="f in CODE_FAMILY_OPTIONS"
            :key="f.value"
            :label="f.label"
            :value="f.value"
          />
        </el-select>
      </div>
      <div class="field">
        <label>字号</label>
        <el-slider
          :model-value="ui.fonts.code_size"
          :min="11"
          :max="18"
          :step="1"
          show-input
          @update:model-value="(value) => ui.updateFonts({ code_size: Number(Array.isArray(value) ? value[0] : value) })"
        />
      </div>
    </section>

    <section class="card">
      <h2>侧栏 / 导航</h2>
      <div class="field">
        <label>字号</label>
        <el-slider
          :model-value="ui.fonts.sidebar_size"
          :min="11"
          :max="16"
          :step="1"
          show-input
          @update:model-value="(value) => ui.updateFonts({ sidebar_size: Number(Array.isArray(value) ? value[0] : value) })"
        />
      </div>
    </section>

    <section class="card">
      <h2>实时预览</h2>
      <div class="preview">
        <p class="preview__text" :style="preview_style">
          这是对话正文的预览：Agent 会在这里返回结果，字号与字体可单独调整。
        </p>
        <pre class="preview__code" :style="preview_code_style">const answer = 17 * 23; // 391</pre>
        <p class="preview__side">侧栏字号预览：项目 · 对话 · 设置</p>
      </div>
    </section>

    <div class="acts">
      <el-button @click="reset_fonts">恢复默认字体</el-button>
      <el-button type="primary" @click="reset_all">全部恢复默认</el-button>
    </div>
  </div>
</template>

<style scoped>
.appearance {
  max-width: 860px;
  margin: 0 auto;
  padding: 28px 28px 64px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.appearance__head h1 {
  margin: 0 0 6px;
  font-size: 22px;
}
.appearance__head p {
  margin: 0;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}
.card {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 18px;
  background: var(--surface, transparent);
}
.card h2 {
  margin: 0 0 14px;
  font-size: 14px;
  font-weight: 600;
}
.theme-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.theme-card {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 38px;
  padding: 0 16px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: transparent;
  color: var(--text-2, #b4b4b4);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}
.theme-card.is-on {
  border-color: var(--text, #ececec);
  color: var(--text, #ececec);
  background: var(--surface-2, rgba(255, 255, 255, 0.08));
}
.theme-lang {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.theme-lang__value {
  color: var(--text-2, #b4b4b4);
}
.field {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.field:last-child {
  margin-bottom: 0;
}
.field > label {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.preview {
  border: 1px dashed var(--border);
  border-radius: 10px;
  padding: 14px 16px;
  background: var(--bg, transparent);
}
.preview__text {
  margin: 0 0 12px;
  line-height: 1.7;
}
.preview__code {
  margin: 0 0 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--surface-2, rgba(255, 255, 255, 0.06));
  overflow-x: auto;
}
.preview__side {
  margin: 0;
  font-size: var(--vb-font-sidebar-size, 13px);
  color: var(--text-2, #b4b4b4);
}
.acts {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
</style>

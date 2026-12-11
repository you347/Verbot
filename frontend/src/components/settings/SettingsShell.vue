<script setup lang="ts">
/**
 * 本文件用途：设置页外壳（参考图5）—— 左侧分组导航 + 右侧内容面板。
 * 依据：需求「设置排版左侧导航栏，点哪个右侧就出现哪个设置」。
 * 说明：子页面通过嵌套路由渲染在右侧；旧路由（/profile、/models 等）统一重定向到这里。
 */
import { RouterLink, RouterView, useRoute } from 'vue-router'
import AppIcon from '@/components/shell/AppIcon.vue'
import BorderBeam from '@/components/leibox/border-beam/BorderBeam.vue'
import type { IconName } from '@/components/shell/icons'

interface SettingsNavItem {
  to: string
  label: string
  icon: IconName
}

interface SettingsNavGroup {
  label: string
  items: SettingsNavItem[]
}

const groups: SettingsNavGroup[] = [
  {
    label: '账号',
    items: [{ to: '/settings/account', label: '账号与安全', icon: 'user' }]
  },
  {
    label: '通用',
    items: [{ to: '/settings/appearance', label: '外观与字体', icon: 'sun' }]
  },
  {
    label: '能力',
    items: [
      { to: '/settings/models', label: '模型与思考', icon: 'grid' },
      { to: '/settings/tools', label: '工具中心', icon: 'sliders' },
      { to: '/settings/mcp', label: 'MCP 与集成', icon: 'external' },
      { to: '/settings/skills', label: '技能中心', icon: 'code' },
      { to: '/settings/memory', label: '记忆管理', icon: 'archive' }
    ]
  },
  {
    label: '数据',
    items: [{ to: '/settings/usage', label: '用量与成本', icon: 'chart' }]
  },
  {
    label: '其他',
    items: [
      { to: '/settings/voice', label: '语音助手', icon: 'mic' },
      { to: '/settings/help', label: '帮助与关于', icon: 'help' }
    ]
  }
]

const route = useRoute()

function is_active(to: string): boolean {
  return route.path === to || route.path.startsWith(`${to}/`)
}
</script>

<template>
  <div class="st">
    <aside class="st__nav" aria-label="设置导航">
      <RouterLink to="/dashboard" class="st__back">
        <AppIcon name="panelLeft" :size="16" />
        <span>返回应用</span>
      </RouterLink>

      <div v-for="group in groups" :key="group.label" class="st__group">
        <p class="st__caption">{{ group.label }}</p>
        <RouterLink
          v-for="item in group.items"
          :key="item.to"
          :to="item.to"
          class="st__item"
          :class="{ 'is-active': is_active(item.to) }"
          :title="item.label"
        >
          <BorderBeam v-if="is_active(item.to)" :size="1.2" :duration="6" />
          <AppIcon :name="item.icon" :size="17" />
          <span class="st__label">{{ item.label }}</span>
        </RouterLink>
      </div>
    </aside>

    <section class="st__content">
      <RouterView />
    </section>
  </div>
</template>

<style scoped>
.st {
  height: 100%;
  display: flex;
  overflow: hidden;
  background: var(--bg);
}
.st__nav {
  flex: none;
  width: 232px;
  padding: 18px 12px 24px;
  overflow-y: auto;
  border-right: 1px solid var(--border);
  background: var(--surface, transparent);
}
.st__back {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 18px;
  padding: 6px 8px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}
.st__back:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.06));
  color: var(--text, #ececec);
}
.st__group {
  margin-bottom: 14px;
}
.st__caption {
  margin: 0 0 4px;
  padding: 0 10px;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  letter-spacing: 0.04em;
}
.st__item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 34px;
  padding: 6px 10px;
  border-radius: 8px;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
}
.st__item:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.06));
  color: var(--text, #ececec);
}
.st__item.is-active {
  background: var(--surface-2, rgba(255, 255, 255, 0.09));
  color: var(--text, #ececec);
  font-weight: 600;
}
.st__content {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
}
.st__label {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

@media (max-width: 900px) {
  .st__nav {
    width: 64px;
    padding: 14px 8px;
  }
  .st__label,
  .st__caption,
  .st__back span {
    display: none;
  }
  .st__item,
  .st__back {
    justify-content: center;
    padding: 8px;
  }
}
</style>

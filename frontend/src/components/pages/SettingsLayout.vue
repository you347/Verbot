<script setup lang="ts">
/**
 * 设置型页骨架：标题区（52px）+ 左侧分组锚点（200px）+ 右侧单列（max 720）。
 * 纯展示 + 滚动定位：不 import 任何 api。
 * 规格来源：doc/前端重构/03-二级页面与形象-任务书.md §2.2（设置型）。
 */
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import PageHeader from './PageHeader.vue'
import BorderBeam from '@/components/leibox/border-beam/BorderBeam.vue'

const props = withDefaults(
  defineProps<{
    title: string
    desc?: string
    /** 分组锚点：id 对应页面里 <section id="..."> */
    groups: { id: string; label: string }[]
    /** 嵌入设置页右侧时隐藏自身标题与锚点导航（P3） */
    embedded?: boolean
  }>(),
  { desc: '', embedded: false }
)

const active = ref(props.groups[0]?.id ?? '')
let observer: IntersectionObserver | null = null

function jump(id: string): void {
  active.value = id
  const el = document.getElementById(id)
  if (!el) return
  el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

onMounted(async () => {
  await nextTick()
  if (typeof IntersectionObserver === 'undefined') return
  const targets = props.groups
    .map((group) => document.getElementById(group.id))
    .filter((el): el is HTMLElement => el !== null)
  if (!targets.length) return
  observer = new IntersectionObserver(
    (entries) => {
      const visible = entries
        .filter((entry) => entry.isIntersecting)
        .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
      if (visible.length) active.value = visible[0].target.id
    },
    { root: null, rootMargin: '-64px 0px -52% 0px', threshold: 0 }
  )
  targets.forEach((el) => observer?.observe(el))
})

onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
})
</script>

<template>
  <div class="verbot-page sp" :class="{ 'is-embedded': embedded }">
    <PageHeader :title="title" :desc="desc">
      <slot name="actions" />
    </PageHeader>

    <div class="sp__body" :class="{ 'is-embedded': embedded }">
      <nav v-if="!embedded" class="sp__nav" aria-label="页面分区">
        <a
          v-for="group in groups"
          :key="group.id"
          class="sp__nav-item"
          :class="{ 'is-active': active === group.id }"
          :href="`#${group.id}`"
          @click.prevent="jump(group.id)"
        >
          <BorderBeam v-if="active === group.id" :size="1.2" :duration="6" />
          {{ group.label }}
        </a>
      </nav>

      <div class="sp__col">
        <slot />
      </div>
    </div>
  </div>
</template>

<style scoped>
.verbot-page.sp {
  padding: 0;
  gap: 0;
}

.sp__body {
  flex: 1;
  display: grid;
  grid-template-columns: 200px minmax(0, 720px);
  gap: 32px;
  justify-content: center;
  align-items: start;
  width: 100%;
  padding: 24px var(--sp-6, 24px) 64px;
  box-sizing: border-box;
}
/* 嵌入设置页：只保留内容列（外层的设置左导航已提供分组入口） */
.sp__body.is-embedded {
  display: block;
  max-width: 860px;
  margin: 0 auto;
  padding-top: 8px;
}

.sp__nav {
  position: sticky;
  top: 8px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-top: 2px;
}

.sp__nav-item {
  position: relative;
  display: block;
  padding: 8px 12px;
  border-left: 2px solid transparent;
  border-radius: 0 var(--radius-md, 8px) var(--radius-md, 8px) 0;
  font-size: 13px;
  line-height: 1.4;
  color: var(--text-3, #9b9b9b);
  text-decoration: none;
  transition:
    color var(--dur-fast, 110ms) var(--ease-out, ease),
    background var(--dur-fast, 110ms) var(--ease-out, ease),
    border-color var(--dur-fast, 110ms) var(--ease-out, ease);
}

.sp__nav-item:hover {
  color: var(--text, #ececec);
  background: var(--surface-hover, #2f2f2f);
}

.sp__nav-item.is-active {
  color: var(--text, #ececec);
  font-weight: 600;
  border-left-color: var(--accent, #ececec);
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
}

.sp__nav-item:focus-visible {
  outline: 2px solid var(--accent, #ececec);
  outline-offset: -2px;
}

.sp__col {
  display: flex;
  flex-direction: column;
  gap: 40px;
  min-width: 0;
}

@media (max-width: 860px) {
  .sp__body {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
    padding-top: 16px;
  }

  .sp__nav {
    position: static;
    flex-direction: row;
    flex-wrap: wrap;
    gap: 6px;
  }

  .sp__nav-item {
    padding: 5px 12px;
    border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
    border-radius: var(--radius-pill, 999px);
  }

  .sp__nav-item.is-active {
    border-color: var(--accent, #ececec);
  }
}

@media (prefers-reduced-motion: reduce) {
  .sp__nav-item {
    transition: none;
  }
}
</style>
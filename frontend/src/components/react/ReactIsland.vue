<script setup lang="ts">
/**
 * ReactIsland · React 19 岛宿主
 *
 * 在 Vue 组件树里挂一个独立 React root，用于承载 Libraries.dev 的六个 effect
 * （1:1 复用 npm 包，不做原生重写）。宿主只负责生命周期与 props 同步：
 *   - 挂载时动态 import（Vite 自动分包）；
 *   - props 变化时重新 render，不重建 root；
 *   - 卸载时 queueMicrotask 里 unmount，避免和 Vue DOM 清理抢同一帧；
 *   - module 加载失败 emit error，由调用方决定降级。
 *
 * 边界：不注入 React 全局，不包裹 StrictMode（避免 dev 双调用把 canvas 抖两下）。
 */
import { createElement, type ComponentType } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    /** 动态 import 的 React 组件模块 */
    module: () => Promise<{ default: ComponentType<any> }>
    /** 传给 React 组件的 props（浅层对象；变化时重渲染） */
    componentProps?: Record<string, unknown>
    /** 宿主 class（尺寸/定位由调用方给） */
    hostClass?: string
    /** 延迟挂载毫秒数；用于空闲时再加载重效果 */
    mountDelay?: number
  }>(),
  {
    componentProps: () => ({}),
    hostClass: '',
    mountDelay: 0
  }
)

const emit = defineEmits<{
  error: [unknown]
  ready: []
}>()

const host = ref<HTMLDivElement | null>(null)
const island_state = ref<'loading' | 'ready' | 'error'>('loading')
const island_error = ref('')
let root: Root | null = null
let component: ComponentType<any> | null = null
let disposed = false
let timer: ReturnType<typeof setTimeout> | null = null

function render(): void {
  if (!root || !component) return
  root.render(createElement(component, props.componentProps))
}

async function mount(): Promise<void> {
  island_state.value = 'loading'
  island_error.value = ''
  try {
    const mod = await props.module()
    if (disposed || !host.value) return
    component = mod.default
    const container = document.createElement('div')
    container.className = 'vb-island'
    host.value.appendChild(container)
    root = createRoot(container)
    render()
    island_state.value = 'ready'
    emit('ready')
  } catch (error) {
    island_error.value = error instanceof Error ? error.message : String(error)
    island_state.value = 'error'
    emit('error', error)
  }
}

onMounted(() => {
  if (props.mountDelay > 0) {
    timer = setTimeout(() => {
      timer = null
      void mount()
    }, props.mountDelay)
    return
  }
  void mount()
})

watch(() => props.componentProps, render, { deep: true })

onBeforeUnmount(() => {
  disposed = true
  if (timer !== null) {
    clearTimeout(timer)
    timer = null
  }
  const current = root
  root = null
  if (current) queueMicrotask(() => current.unmount())
})
</script>

<template>
  <div ref="host" :class="hostClass" data-react-island>
    <div
      v-if="island_state !== 'ready'"
      class="react-island-state"
      role="status"
      :aria-label="island_state === 'error' ? 'React 区域加载失败' : 'React 区域加载中'"
    >
      <template v-if="island_state === 'error'">
        模块加载失败{{ island_error ? `：${island_error}` : '' }}
      </template>
      <template v-else>加载中…</template>
    </div>
  </div>
</template>

<style scoped>
.react-island-state {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  min-height: 48px;
  padding: 12px;
  color: var(--text-3, #9b9b9b);
  font-size: 12px;
  text-align: center;
  overflow: hidden;
}
</style>

<script setup lang="ts">
/**
 * GeneratedImageFx · 生成图片 reveal（img-fx 1:1）
 *
 * 只用于 Agent 产出的图片预览：图片 URL 到达后由 img-fx 从像素噪声
 * reveal 成真图；减少动态偏好、WebGL 不可用或加载失败时退回普通 <img>。
 * 图片本体仍来自调用方的受控 blob/URL，本组件不取数。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{
    src: string
    alt: string
    generating?: boolean
    height?: number
  }>(),
  {
    generating: false,
    height: 320
  }
)

const emit = defineEmits<{ error: [unknown] }>()

const host = ref<HTMLElement | null>(null)
const width = ref(480)
const failed = ref(false)
const reduced = ref(false)
let observer: ResizeObserver | null = null

const load_image = () => import('@/react/effects/ImageGenerationIsland')

const island_props = computed(() => ({
  src: props.src,
  generating: props.generating,
  alt: props.alt,
  width: Math.max(160, Math.round(width.value)),
  height: Math.max(160, Math.round(props.height)),
  reducedMotion: reduced.value,
  /** WebGL/渲染失败：切回普通 img（不重试，避免同屏反复初始化失败） */
  onError: () => {
    failed.value = true
  }
}))

onMounted(() => {
  reduced.value =
    typeof window !== 'undefined' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  if (host.value && typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver((entries) => {
      const entry = entries[0]
      if (entry) width.value = entry.contentRect.width
    })
    observer.observe(host.value)
    width.value = host.value.clientWidth || width.value
  }
})

onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
})
</script>

<template>
  <div ref="host" class="generated-image" :style="{ height: `${height}px` }">
    <img
      v-if="reduced || failed"
      :src="src"
      :alt="alt"
      class="generated-image__plain"
      @error="emit('error', $event)"
    />
    <ReactIsland
      v-else
      :module="load_image"
      :component-props="island_props"
      class="generated-image__island"
      @error="failed = true"
    />
  </div>
</template>

<style scoped>
.generated-image {
  width: 100%;
  min-height: 160px;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  border-radius: var(--radius-md, 12px);
  background: var(--surface-2, #262626);
}

.generated-image__island {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
}

.generated-image__plain {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  border-radius: var(--radius-md, 12px);
}
</style>
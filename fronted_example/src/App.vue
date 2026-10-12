<script setup>
import { onMounted, onBeforeUnmount } from 'vue'
import { useStore } from './store'

const store = useStore()

// Windows 快捷键（P0 仅支持 Windows）
const onKeydown = e => {
  if (e.ctrlKey && e.key.toLowerCase() === 'l') {
    e.preventDefault()
    store.openNewTask()
  }
  if (e.ctrlKey && e.key === '.') {
    e.preventDefault()
    window.dispatchEvent(new CustomEvent('verbot:interrupt'))
  }
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <router-view />
</template>

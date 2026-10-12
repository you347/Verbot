<script setup>
const props = defineProps({
  status: { type: String, default: 'idle' },
  label: { type: String, default: '' }
})

const labelMap = {
  idle: 'idle',
  running: 'running',
  planning: 'planning',
  executing: 'executing',
  waiting_input: 'waiting_input',
  done: 'done',
  error: 'error',
  retrying: 'retrying'
}
</script>

<template>
  <span class="badge" :class="`is-${status}`">
    <i class="dot" />{{ label || labelMap[status] || status }}
  </span>
</template>

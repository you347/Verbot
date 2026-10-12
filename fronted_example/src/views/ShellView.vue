<script setup>
import { useRoute } from 'vue-router'
import TopBar from '../components/TopBar.vue'
import NewTaskModal from '../components/NewTaskModal.vue'
import AgentDrawer from '../components/AgentDrawer.vue'
import { useStore } from '../store'

const route = useRoute()
const store = useStore()
</script>

<template>
  <div class="shell" @click="store.closeMessages">
    <!-- 工作台使用自己的三栏布局，顶栏由内部实现紧凑模式 -->
    <template v-if="route.path === '/workbench'">
      <router-view />
    </template>
    <template v-else>
      <TopBar @click.stop />
      <main class="main">
        <router-view />
      </main>
    </template>
    <NewTaskModal />
    <AgentDrawer />
  </div>
</template>

<style scoped>
.shell { height: 100vh; display: flex; flex-direction: column; overflow: hidden; }
.main { flex: 1; overflow-y: auto; padding: 24px 28px; }
</style>

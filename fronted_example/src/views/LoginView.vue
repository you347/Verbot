<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'

const router = useRouter()
const account = ref('')
const password = ref('')

const login = () => {
  // TODO: POST /api/auth/login
  router.push('/workbench')
}
</script>

<template>
  <div class="login">
    <div class="panel card">
      <div class="brand">
        <span class="logo">V</span>
        <div>
          <div class="name">Verbot</div>
          <div class="slogan">多智能体桌面协作助手</div>
        </div>
      </div>

      <input v-model="account" placeholder="账号 / 邮箱" @keydown.enter="login" />
      <input v-model="password" type="password" placeholder="密码" @keydown.enter="login" />
      <button class="btn btn-primary login-btn" @click="login">登录</button>

      <div class="foot mono">
        <span>本地优先 · 数据不出机</span>
        <span>P0 · Windows</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.login {
  height: 100vh;
  display: flex; align-items: center; justify-content: center;
  background: var(--bg);
}
.panel {
  width: 360px;
  padding: 32px 28px;
  display: flex; flex-direction: column; gap: 14px;
  box-shadow: var(--shadow-lg);
}
.brand { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }
.logo {
  width: 44px; height: 44px; border-radius: 12px;
  background: var(--accent); color: #fff;
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 22px; font-weight: 700; font-family: var(--font-latin);
}
.name { font-size: 20px; font-weight: 700; font-family: var(--font-latin); }
.slogan { font-size: 12px; color: var(--text-3); margin-top: 2px; }
.login-btn { width: 100%; padding: 10px; }
.foot {
  display: flex; justify-content: space-between;
  font-size: 11px; color: var(--text-3);
  border-top: 1px solid var(--border); padding-top: 12px;
}
</style>

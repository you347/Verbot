<script setup>
import { useStore } from '../store'
import { terminal } from '../data/mock'

const store = useStore()
</script>

<template>
  <div class="profile-page">
    <h1>个人中心</h1>
    <p class="sub">账号、模型服务与本地偏好设置</p>

    <div class="cols">
      <section class="card block">
        <div class="b-title">账号</div>
        <div class="user">
          <span class="avatar">小</span>
          <div>
            <div class="uname">xiaoming</div>
            <div class="dim mono">Lenovo-PC · Windows 11</div>
          </div>
        </div>
        <div class="kv"><span>数据存储</span><span class="dim">本地 SQLite · 数据不出机</span></div>
      </section>

      <section class="card block">
        <div class="b-title">模型服务</div>
        <div class="kv mono"><span>DeepSeek</span><span class="ok">已连接 · sk-****e7f</span></div>
        <div class="kv mono"><span>Claude</span><span class="ok">已连接 · sk-****m2c</span></div>
        <div class="kv mono"><span>TTS</span><span class="dim">edge-tts · 边缘播报</span></div>
        <div class="note dim">API Key 使用 AES-256 加密后本地存储，仅显示掩码。</div>
      </section>

      <section class="card block">
        <div class="b-title">外观</div>
        <div class="theme-pick">
          <button class="t-btn" :class="{ on: store.state.theme === 'dark' }" @click="store.setTheme('dark')">深色</button>
          <button class="t-btn" :class="{ on: store.state.theme === 'light' }" @click="store.setTheme('light')">浅色</button>
        </div>
      </section>

      <section class="card block">
        <div class="b-title">桌面终端（ESP32）</div>
        <div class="kv"><span>状态</span><span class="ok">● 在线 · {{ terminal.protocol }}</span></div>
        <div class="kv"><span>屏幕</span><span class="dim mono">{{ terminal.screen.size }} TFT</span></div>
        <div class="kv"><span>语音</span><span class="dim">“你好 Verbot” 唤醒</span></div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.profile-page { max-width: 1120px; margin: 0 auto; }
h1 { font-size: 20px; }
.sub { color: var(--text-3); font-size: 13px; margin: 4px 0 18px; }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.block { padding: 18px; display: flex; flex-direction: column; gap: 10px; }
.b-title { font-weight: 600; font-size: 14px; }
.user { display: flex; align-items: center; gap: 12px; }
.avatar {
  width: 42px; height: 42px; border-radius: 50%;
  background: var(--accent); color: #fff;
  display: inline-flex; align-items: center; justify-content: center;
  font-weight: 600;
}
.uname { font-weight: 600; }
.kv { display: flex; justify-content: space-between; font-size: 13px; padding: 4px 0; gap: 12px; }
.dim { color: var(--text-3); }
.ok { color: var(--st-running); }
.note { font-size: 12px; border-top: 1px solid var(--border); padding-top: 10px; }
.theme-pick { display: flex; gap: 8px; }
.t-btn {
  flex: 1; padding: 10px;
  border: 1px solid var(--border-strong); border-radius: var(--radius-sm);
  color: var(--text-2);
}
.t-btn.on { background: var(--accent-tint); color: var(--accent-text); border-color: transparent; }
</style>

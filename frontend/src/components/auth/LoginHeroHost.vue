<script setup lang="ts">
/**
 * 登录页品牌侧栏（纯 Vue，宽屏显示 / 窄屏由 Login.vue 隐藏）。
 * 文案与数字都是真实产品事实（登录方式、验证码节奏），不做假数据修饰。
 * 配色遵循 Verbot 视觉方向：单色文字为主 + 品牌青扫光点缀。
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'

/** 扫光会依次揭示的词，循环播放。 */
const SWEEP_WORDS = ['替你动手', '自己找答案', '把活干完']

const STATS = [
  { value: 3, unit: '种', label: '登录方式' },
  { value: 60, unit: '秒', label: '验证码重发间隔' },
  { value: 5, unit: '分钟', label: '验证码有效期' }
]

const word_index = ref(0)
let word_timer: ReturnType<typeof setInterval> | null = null

function prefers_reduced_motion(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  )
}

onMounted(() => {
  if (prefers_reduced_motion()) return
  word_timer = setInterval(() => {
    word_index.value = (word_index.value + 1) % SWEEP_WORDS.length
  }, 3050)
})

onBeforeUnmount(() => {
  if (word_timer) {
    clearInterval(word_timer)
    word_timer = null
  }
})
</script>

<template>
  <div class="auth-hero" data-login-hero>
    <p class="auth-hero__eyebrow">
      <span class="auth-hero__dot" aria-hidden="true" />
      Verbot · 本地 Agent 工作台
    </p>

    <h2 class="auth-hero__title">
      <span>让 Agent </span>
      <span class="auth-hero__word">
        <Transition name="auth-hero-word" mode="out-in">
          <span :key="word_index" class="auth-hero__word-text">{{ SWEEP_WORDS[word_index] }}</span>
        </Transition>
      </span>
    </h2>

    <p class="auth-hero__desc">
      描述目标，拆解步骤，调用工具，<br />
      直到任务真正完成。
    </p>

    <dl class="auth-hero__stats">
      <div v-for="stat in STATS" :key="stat.label" class="auth-hero__stat">
        <dt class="auth-hero__stat-label">{{ stat.label }}</dt>
        <dd class="auth-hero__stat-value">
          {{ stat.value }}<span class="auth-hero__stat-unit">{{ stat.unit }}</span>
        </dd>
      </div>
    </dl>
  </div>
</template>

<style scoped>
.auth-hero {
  display: flex;
  flex-direction: column;
  gap: 28px;
  width: 100%;
}

.auth-hero__eyebrow {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--text-3);
}

.auth-hero__dot {
  display: inline-block;
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--vb-cyan);
}

.auth-hero__title {
  margin: 0;
  font-family: var(--font-display, var(--font-head, var(--font-ui)));
  font-size: clamp(28px, 3vw, 40px);
  font-weight: var(--fw-semibold);
  line-height: 1.22;
  letter-spacing: -0.02em;
  color: var(--text);
}

.auth-hero__word {
  display: inline-block;
}

.auth-hero__word-text {
  display: inline-block;
  color: var(--text);
}

/* 青扫光只做掠过的一瞬，文字主体始终是 var(--text)，浅色主题上仍满足大标题对比 */
@supports ((-webkit-background-clip: text) or (background-clip: text)) {
  .auth-hero__word-text {
    background-image: linear-gradient(
      100deg,
      var(--text) 0%,
      var(--text) 36%,
      var(--vb-cyan) 50%,
      var(--text) 64%,
      var(--text) 100%
    );
    background-size: 260% 100%;
    background-position: 100% 0;
    -webkit-background-clip: text;
    background-clip: text;
    -webkit-text-fill-color: transparent;
    animation: auth-hero-sweep 2.6s var(--ease-out) both;
  }
}

.auth-hero__desc {
  margin: 0;
  font-size: var(--fs-base);
  line-height: 28px;
  color: var(--text-2);
}

.auth-hero__stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin: 0;
  padding-top: 20px;
  border-top: 1px solid var(--border);
}

.auth-hero__stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.auth-hero__stat-label {
  order: 2;
  font-size: var(--fs-xs);
  line-height: 16px;
  color: var(--text-3);
}

.auth-hero__stat-value {
  order: 1;
  display: flex;
  align-items: baseline;
  gap: 4px;
  margin: 0;
  font-size: var(--fs-lg);
  font-weight: var(--fw-semibold);
  line-height: 28px;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}

.auth-hero__stat-unit {
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  color: var(--text-3);
}

.auth-hero-word-enter-active,
.auth-hero-word-leave-active {
  transition:
    opacity 220ms var(--ease-out),
    transform 220ms var(--ease-out),
    filter 220ms var(--ease-out);
}

.auth-hero-word-enter-from {
  opacity: 0;
  transform: translateY(8px);
  filter: blur(6px);
}

.auth-hero-word-leave-to {
  opacity: 0;
  transform: translateY(-8px);
  filter: blur(6px);
}

@keyframes auth-hero-sweep {
  from {
    background-position: 100% 0;
  }
  to {
    background-position: 0% 0;
  }
}

@media (prefers-reduced-motion: reduce) {
  .auth-hero__word-text {
    animation: none;
    background-position: 0% 0;
  }
}
</style>

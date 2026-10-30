<script setup lang="ts">
/**
 * 骨架屏：制图风格的占位动画。
 * 不是转圈，而是灰色横条像蓝图扫描一样从左到右闪过。
 * 三种形态：文本行（list）、卡片（cards）、详情（detail）。
 */
interface Props {
  /** 骨架形态 */
  type?: 'list' | 'cards' | 'detail' | 'table'
  /** 行数 / 卡片数 */
  rows?: number
  /** 是否播放动画（默认 true） */
  animate?: boolean
}

withDefaults(defineProps<Props>(), {
  type: 'list',
  rows: 5,
  animate: true
})
</script>

<template>
  <!-- 列表骨架：多条横线（像未加载的清单行） -->
  <div v-if="type === 'list'" class="sk-list" :class="{ 'sk--anim': animate }">
    <div v-for="i in rows" :key="i" class="sk-list__row">
      <div class="sk-list__mark" />
      <div class="sk-list__body">
        <div class="sk-line" :style="{ width: `${60 + (i % 3) * 18}%` }" />
        <div class="sk-line sk-line--short" :style="{ width: `${30 + (i % 2) * 20}%` }" />
      </div>
      <div class="sk-list__acts" />
    </div>
  </div>

  <!-- 卡片骨架：矩形块（像未加载的图幅卡） -->
  <div v-else-if="type === 'cards'" class="sk-cards" :class="{ 'sk--anim': animate }">
    <div v-for="i in rows" :key="i" class="sk-card">
      <div class="sk-card__bar" />
      <div class="sk-card__body">
        <div class="sk-line" style="width: 72%" />
        <div class="sk-line sk-line--short" style="width: 45%" />
      </div>
      <div class="sk-card__foot" />
    </div>
  </div>

  <!-- 详情骨架：标题 + 字段栏 + 步骤链 -->
  <div v-else-if="type === 'detail'" class="sk-detail" :class="{ 'sk--anim': animate }">
    <div class="sk-detail__head">
      <div class="sk-line" style="width: 55%" />
      <div class="sk-box" />
    </div>
    <div class="sk-detail__fields">
      <div v-for="i in 4" :key="i" class="sk-detail__field">
        <div class="sk-line sk-line--short" style="width: 40%" />
        <div class="sk-line" style="width: 30%" />
      </div>
    </div>
    <div v-for="i in 3" :key="`s${i}`" class="sk-detail__step">
      <div class="sk-box sk-box--round" />
      <div class="sk-line" :style="{ width: `${50 + (i % 3) * 15}%` }" />
    </div>
  </div>

  <!-- 表格骨架：几行横条（像未加载的字段行） -->
  <div v-else-if="type === 'table'" class="sk-table" :class="{ 'sk--anim': animate }">
    <div v-for="i in rows" :key="i" class="sk-table__row">
      <div class="sk-line" :style="{ width: `${40 + (i % 4) * 15}%` }" />
    </div>
  </div>
</template>

<style scoped>
/* ---------- 通用骨架元素 ---------- */
.sk-line {
  height: 10px;
  border-radius: var(--radius-sm);
  background: var(--surface-3);
}
.sk-line--short {
  height: 8px;
}
.sk-box {
  width: 22px;
  height: 22px;
  border-radius: var(--radius-sm);
  background: var(--surface-3);
}
.sk-box--round {
  border-radius: 50%;
}

/* ---------- 动画：蓝图扫描 ---------- */
@keyframes sk-scan {
  0% {
    background-position: -200% 0;
  }
  100% {
    background-position: 200% 0;
  }
}
.sk--anim .sk-line,
.sk--anim .sk-box,
.sk--anim .sk-card,
.sk--anim .sk-list__row,
.sk--anim .sk-table__row,
.sk--anim .sk-detail__field {
  background: linear-gradient(
    90deg,
    var(--surface-3) 0%,
    var(--surface-2) 40%,
    var(--surface-3) 80%
  );
  background-size: 200% 100%;
  animation: sk-scan 1.6s ease-in-out infinite;
}

/* ---------- 列表 ---------- */
.sk-list {
  display: flex;
  flex-direction: column;
  border-top: 1px solid var(--border-strong);
}
.sk-list__row {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--sp-3);
  padding: var(--sp-2) var(--sp-2) var(--sp-2) 0;
  border-bottom: 1px solid var(--border);
}
.sk-list__mark {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: var(--surface-3);
}
.sk-list__body {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  min-width: 0;
}
.sk-list__acts {
  width: 80px;
  height: 18px;
  border-radius: var(--radius-sm);
  background: var(--surface-3);
}

/* ---------- 卡片 ---------- */
.sk-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: var(--sp-2);
}
.sk-card {
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  overflow: hidden;
  background: var(--surface);
}
.sk-card__bar {
  height: 28px;
  background: var(--surface-2);
  border-bottom: 1px solid var(--border);
}
.sk-card__body {
  padding: var(--sp-2);
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}
.sk-card__foot {
  height: 30px;
  border-top: 1px solid var(--border);
}

/* ---------- 详情 ---------- */
.sk-detail {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  overflow: hidden;
}
.sk-detail__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3);
  padding: var(--sp-3) var(--sp-4) var(--sp-3);
  border-bottom: 1px solid var(--border-strong);
}
.sk-detail__fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1px;
  background: var(--border);
  border-bottom: 1px solid var(--border);
}
.sk-detail__field {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface);
}
.sk-detail__step {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr);
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-4);
  border-top: 1px solid var(--border);
}

/* ---------- 表格 ---------- */
.sk-table {
  border-top: 1px solid var(--border-strong);
  display: flex;
  flex-direction: column;
}
.sk-table__row {
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--border);
}

/* 降低动效：系统开启「减少动态效果」时一律立即到位 */
@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    animation-duration: 0.001ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.001ms !important;
  }
}
</style>
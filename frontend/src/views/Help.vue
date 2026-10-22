<script setup lang="ts">
/**
 * 帮助页：上手引导、快捷键、FAQ。
 * 改绘后：
 *   - 上手引导 → 编号圆 + 引线 + 标题 + 说明（类似任务详情步骤链）
 *   - 快捷键   → 等宽键帽 + 动作描述
 *   - FAQ      → 可折叠清单（展开时像剖面图展开）
 */
import { ref } from 'vue'

/** 上手引导步骤 */
const steps = [
  {
    title: '启动依赖服务',
    detail: '在仓库根目录执行 .\\scripts\\dev.ps1 start，启动 MySQL(3306) 与 Redis(6379/8001)。'
  },
  {
    title: '启动 AI 服务（Python）',
    detail: 'conda activate verbot 后进入 ai-python，执行 uvicorn app.main:app --reload --port 8000。'
  },
  {
    title: '启动 Java 后端',
    detail: '进入 backend-java，执行 .\\mvnw spring-boot:run，对外提供 HTTP REST(:8080)。'
  },
  {
    title: '启动前端',
    detail: '在前端目录执行 npm install 与 npm run dev，浏览器打开 http://localhost:5173。'
  },
  {
    title: '验证实时通道',
    detail: '登录后工作台右上角显示「实时通道在线」，说明已连接 Python 的 WebSocket（ws://localhost:8000/ws/agent_status）。'
  }
]

/** 快捷键（含本期新增） */
const shortcuts = [
  { keys: 'Ctrl / ⌘ + K', action: '唤起命令面板（全局搜索与跳转）' },
  { keys: 'Esc', action: '关闭弹窗 / 命令面板 / 通知中心 / 任务详情抽屉' },
  { keys: '← / →', action: '在任务详情抽屉里切换上一条/下一条' },
  { keys: '↑ / ↓', action: '在命令面板的结果列表里移动选择' },
  { keys: 'Enter', action: '提交搜索、确认弹窗、执行命令面板当前项' }
]

/** FAQ */
const faqs = [
  {
    q: '为什么页面没有数据？',
    a: '工作台/列表页的数据全部来自后端真实接口（Java :8080）与实时事件（Python :8000）。若后端未启动、未登录或 Token 失效，页面会显示空态而不使用任何模拟数据。'
  },
  {
    q: '实时状态不更新怎么办？',
    a: '检查底部状态栏「实时通道」指示灯。断开后客户端会按 1s→2s→4s→8s→16s→30s 退避重连，最多 10 次；重连成功后会调用 GET /api/v1/agents/status 做全量恢复。'
  },
  {
    q: '前端为什么只请求 8080，不直接连 8000？',
    a: '架构边界：业务数据只经 Java REST（:8080）；实时链路不绕 Java，Python 直接通过 WebSocket 推送状态给前端。'
  },
  {
    q: '验证码有什么限制？',
    a: '6 位数字、5 分钟有效；同一手机号/邮箱 60 秒内不可重复发送，失败 5 次作废。'
  },
  {
    q: '命令面板能搜到什么？',
    a: '空输入时显示动作、页面和最近访问；输入关键词后即时过滤任务、智能体、产出、技能和对话结果。'
  },
  {
    q: '机器监听模式在哪里？',
    a: '桌面语音助手页的「机器监听」属于 P5 硬件（ESP32）模式，P0-P4 使用电脑监听平替，接口与硬件均在 P5 启用。'
  }
]

/** 当前展开的 FAQ 索引（-1 表示全收） */
const open_idx = ref(-1)

function toggle_faq(i: number): void {
  open_idx.value = open_idx.value === i ? -1 : i
}
</script>

<template>
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">帮助</h2>
        <p class="verbot-page__subtitle">上手引导、快捷键与常见问题</p>
      </div>
    </div>

    <!-- ========== 上手引导：编号圆 + 引线 + 说明 ========== -->
    <section class="verbot-card">
      <div class="phead">
        <h3 class="phead__label">上手引导</h3>
        <div class="phead__sep" />
        <span class="mono">{{ steps.length }} 步</span>
      </div>
      <div class="guide">
        <div v-for="(step, i) in steps" :key="step.title" class="gstep">
          <span class="callout" aria-hidden="true">{{ String(i + 1).padStart(2, '0') }}</span>
          <div class="gstep__body">
            <div class="gstep__title">{{ step.title }}</div>
            <div class="gstep__detail">{{ step.detail }}</div>
          </div>
        </div>
      </div>
    </section>

    <!-- ========== 快捷键：键帽 + 动作 ========== -->
    <section class="verbot-card">
      <div class="phead">
        <h3 class="phead__label">快捷键</h3>
        <div class="phead__sep" />
        <span class="mono">{{ shortcuts.length }} 条</span>
      </div>
      <div class="kgrid">
        <div v-for="sc in shortcuts" :key="sc.keys" class="krow">
          <span class="krow__keys">
            <span v-for="k in sc.keys.split(' / ').map(s=>s.trim())" :key="k" class="kcap mono">{{ k }}</span>
          </span>
          <span class="krow__action">{{ sc.action }}</span>
        </div>
      </div>
    </section>

    <!-- ========== FAQ：可折叠清单 ========== -->
    <section class="verbot-card">
      <div class="phead">
        <h3 class="phead__label">常见问题</h3>
        <div class="phead__sep" />
        <span class="mono">{{ faqs.length }} 条</span>
      </div>
      <div class="faq-list">
        <div
          v-for="(item, i) in faqs"
          :key="item.q"
          class="faq-item"
          :class="{ open: open_idx === i }"
        >
          <button type="button" class="faq-q" @click="toggle_faq(i)">
            <span class="faq-q__mark" aria-hidden="true">?</span>
            <span class="faq-q__text">{{ item.q }}</span>
            <span class="faq-q__arrow" aria-hidden="true">+</span>
          </button>
          <Transition name="expand">
            <div v-show="open_idx === i" class="faq-a">
              <p>{{ item.a }}</p>
            </div>
          </Transition>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
/* ============ 节头（与 Profile 同构） ============ */
.phead {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  margin-bottom: var(--sp-3);
}
.phead__label {
  margin: 0;
  font-family: var(--font-cond);
  /* 中文眉标不是纯装饰，最小 12px */
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--text-3);
}
.phead__sep {
  flex: 1;
  height: 1px;
  background: var(--border);
}
.phead .mono {
  font-size: var(--fs-xs);
  color: var(--text-4);
}

/* ============ 上手引导步骤 ============ */
.guide {
  display: flex;
  flex-direction: column;
}
.gstep {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr);
  align-items: flex-start;
  gap: var(--sp-3);
  padding: var(--sp-2) 0;
  border-top: 1px solid var(--border);
}
.gstep:first-child {
  border-top: none;
  padding-top: 0;
}
.gstep__body {
  min-width: 0;
}
.gstep__title {
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--text);
}
.gstep__detail {
  margin-top: 2px;
  font-size: var(--fs-xs);
  line-height: var(--lh-base);
  color: var(--text-3);
}

/* 编号圆（复用全局 .callout） */
.callout {
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1.5px solid var(--border-strong);
  border-radius: 50%;
  font-family: var(--font-mono);
  font-size: var(--fs-nano);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.02em;
  color: var(--text-3);
  flex: none;
}

/* ============ 快捷键网格 ============ */
.kgrid {
  display: flex;
  flex-direction: column;
  gap: 1px;
  background: var(--border);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  overflow: hidden;
}
.krow {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-4);
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface);
  min-height: 38px;
}
.krow__keys {
  display: flex;
  flex-wrap: wrap;
  gap: var(--sp-1);
  flex: none;
}
.kcap {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 22px;
  padding: 0 var(--sp-2);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text);
  box-shadow: 0 1px 0 var(--border-strong);
}
.krow__action {
  min-width: 0;
  font-size: var(--fs-sm);
  color: var(--text-2);
  text-align: right;
}

/* ============ FAQ 清单 ============ */
.faq-list {
  display: flex;
  flex-direction: column;
}
.faq-item {
  border-top: 1px solid var(--border);
}
.faq-item:first-child {
  border-top: none;
}
.faq-q {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr) 22px;
  align-items: center;
  gap: var(--sp-3);
  width: 100%;
  padding: var(--sp-2) 0;
  text-align: left;
  color: var(--text);
  transition: color var(--dur-fast) var(--ease-out);
}
.faq-q:hover {
  color: var(--accent);
}
.faq-q__mark {
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1.5px solid var(--border-strong);
  border-radius: 50%;
  font-family: var(--font-mono);
  font-size: var(--fs-micro);
  font-weight: var(--fw-semibold);
  color: var(--text-3);
}
.faq-item.open .faq-q__mark {
  border-color: var(--accent);
  color: var(--accent);
}
.faq-q__text {
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.faq-q__arrow {
  font-family: var(--font-mono);
  font-size: var(--fs-base);
  color: var(--text-4);
  text-align: center;
  transition: transform var(--dur-mid) var(--ease-out), color var(--dur-mid) var(--ease-out);
}
.faq-item.open .faq-q__arrow {
  transform: rotate(45deg);
  color: var(--accent);
}

.faq-a {
  padding: 0 0 var(--sp-3) var(--sp-8);
}
.faq-a p {
  margin: 0;
  font-size: var(--fs-xs);
  line-height: var(--lh-base);
  color: var(--text-3);
}

/* 展开过渡 */
.expand-enter-active,
.expand-leave-active {
  transition: opacity 180ms var(--ease-out), transform 180ms var(--ease-out);
}
.expand-enter-from,
.expand-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}
</style>
<script setup lang="ts">
/**
 * 帮助（设置型：左侧分组锚点 200px + 右侧单列 max 720）。
 * 三组：上手引导 / 快捷键 / 常见问题（手风琴：标题 14px，正文 13px）。
 * 文案沿用原有说明，不新增未经核实的内容。
 */
import { ref } from 'vue'
import SettingsLayout from '@/components/pages/SettingsLayout.vue'

const GROUPS = [
  { id: 'guide', label: '上手引导' },
  { id: 'shortcuts', label: '快捷键' },
  { id: 'faq', label: '常见问题' }
]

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
    detail: '进入 backend-java，执行 .\\mvnw spring-boot:run，对外提供 HTTP REST(:8082)。'
  },
  {
    title: '启动前端',
    detail: '在前端目录执行 npm install 与 npm run dev，浏览器打开 http://localhost:5175。'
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
    a: '工作台/列表页的数据全部来自后端真实接口（Java :8082）与实时事件（Python :8000）。若后端未启动、未登录或 Token 失效，页面会显示空态而不使用任何模拟数据。'
  },
  {
    q: '实时状态不更新怎么办？',
    a: '检查底部状态栏「实时通道」指示灯。断开后客户端会按 1s→2s→4s→8s→16s→30s 退避重连，最多 10 次；重连成功后会调用 GET /api/v1/agents/status 做全量恢复。'
  },
  {
    q: '前端为什么只请求 8082，不直接连 8000？',
    a: '架构边界：业务数据只经 Java REST（:8082）；实时链路不绕 Java，Python 直接通过 WebSocket 推送状态给前端。'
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
  <SettingsLayout title="帮助" desc="上手引导、快捷键与常见问题" :groups="GROUPS">
    <!-- ==================== 上手引导 ==================== -->
    <section id="guide" class="sp-sec">
      <h2 class="sp-sec__title">上手引导</h2>
      <div class="hp-steps">
        <div v-for="(step, i) in steps" :key="step.title" class="hp-step">
          <span class="hp-step__no">{{ String(i + 1).padStart(2, '0') }}</span>
          <div class="hp-step__body">
            <div class="hp-step__title">{{ step.title }}</div>
            <div class="hp-step__detail">{{ step.detail }}</div>
          </div>
        </div>
      </div>
    </section>

    <!-- ==================== 快捷键 ==================== -->
    <section id="shortcuts" class="sp-sec">
      <h2 class="sp-sec__title">快捷键</h2>
      <div class="hp-keys">
        <div v-for="sc in shortcuts" :key="sc.keys" class="hp-key">
          <span class="hp-key__caps">
            <kbd v-for="k in sc.keys.split(' / ').map((s) => s.trim())" :key="k" class="hp-cap">
              {{ k }}
            </kbd>
          </span>
          <span class="hp-key__action">{{ sc.action }}</span>
        </div>
      </div>
    </section>

    <!-- ==================== 常见问题 ==================== -->
    <section id="faq" class="sp-sec">
      <h2 class="sp-sec__title">常见问题</h2>
      <div class="hp-faq">
        <div v-for="(item, i) in faqs" :key="item.q" class="hp-faq__item" :class="{ 'is-open': open_idx === i }">
          <button
            type="button"
            class="hp-faq__q"
            :aria-expanded="open_idx === i"
            @click="toggle_faq(i)"
          >
            <span class="hp-faq__text">{{ item.q }}</span>
            <span class="hp-faq__arrow" aria-hidden="true">+</span>
          </button>
          <Transition name="hp-expand">
            <div v-show="open_idx === i" class="hp-faq__a">
              <p>{{ item.a }}</p>
            </div>
          </Transition>
        </div>
      </div>
    </section>
  </SettingsLayout>
</template>

<style scoped>
/* ============ 分组 ============ */
.sp-sec {
  display: flex;
  flex-direction: column;
  gap: 12px;
  scroll-margin-top: 16px;
}
.sp-sec__title {
  margin: 0;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--text-3, #9b9b9b);
}

/* ============ 上手引导 ============ */
.hp-steps {
  display: flex;
  flex-direction: column;
}
.hp-step {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr);
  align-items: start;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.hp-step:last-child {
  border-bottom: none;
}
.hp-step__no {
  width: 24px;
  height: 24px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.18));
  border-radius: var(--radius-pill, 999px);
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.hp-step__body {
  min-width: 0;
}
.hp-step__title {
  font-size: 14px;
  font-weight: 500;
  color: var(--text, #ececec);
}
.hp-step__detail {
  margin-top: 2px;
  font-size: 13px;
  line-height: 1.65;
  color: var(--text-2, #5d5d5d);
  word-break: break-word;
}

/* ============ 快捷键 ============ */
.hp-keys {
  display: flex;
  flex-direction: column;
}
.hp-key {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.hp-key:last-child {
  border-bottom: none;
}
.hp-key__caps {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  flex: none;
}
.hp-cap {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 24px;
  padding: 0 8px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.18));
  border-radius: var(--radius-sm, 6px);
  background: var(--surface, #262626);
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text, #ececec);
}
.hp-key__action {
  min-width: 0;
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-2, #5d5d5d);
  text-align: right;
}

/* ============ 手风琴 ============ */
.hp-faq {
  display: flex;
  flex-direction: column;
}
.hp-faq__item {
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.hp-faq__item:first-child {
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.hp-faq__q {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  padding: 12px 0;
  border: none;
  background: transparent;
  text-align: left;
  color: var(--text, #ececec);
  transition: color var(--dur-fast, 110ms) var(--ease-out, ease);
}
.hp-faq__q:hover {
  color: var(--accent-text, #ececec);
  opacity: 0.88;
}
.hp-faq__q:focus-visible {
  outline: 2px solid var(--accent, #ececec);
  outline-offset: 2px;
}
.hp-faq__text {
  min-width: 0;
  font-size: 14px;
  font-weight: 500;
  line-height: 1.5;
}
.hp-faq__arrow {
  flex: none;
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 16px;
  color: var(--text-3, #9b9b9b);
  transition:
    transform var(--dur-mid, 190ms) var(--ease-out, ease),
    color var(--dur-mid, 190ms) var(--ease-out, ease);
}
.hp-faq__item.is-open .hp-faq__arrow {
  transform: rotate(45deg);
  color: var(--text, #ececec);
}
.hp-faq__a {
  padding: 0 0 14px;
}
.hp-faq__a p {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-2, #5d5d5d);
}

.hp-expand-enter-active,
.hp-expand-leave-active {
  transition:
    opacity 180ms var(--ease-out, ease),
    transform 180ms var(--ease-out, ease);
}
.hp-expand-enter-from,
.hp-expand-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

@media (max-width: 640px) {
  .hp-key {
    flex-direction: column;
    align-items: flex-start;
    gap: 6px;
  }
  .hp-key__action {
    text-align: left;
  }
}

@media (prefers-reduced-motion: reduce) {
  .hp-faq__q,
  .hp-faq__arrow,
  .hp-expand-enter-active,
  .hp-expand-leave-active {
    transition: none;
  }
}
</style>
<script setup lang="ts">
/**
 * 本文件用途：帮助页（上手引导、快捷键、FAQ）。
 * 依据契约：scaffold_spec.md 第 9 节 Help / 第 1 节端口表 / 第 5 节认证流程 / 第 7 节 WebSocket 事件
 * 主要责任：提供真实可用的上手说明（端口、启动顺序、认证与实时通道），不放置占位文案。
 * 说明：本页为静态说明文档，不请求后端接口，因此不涉及数据。
 */

/** 上手引导步骤（与根 README 的启动顺序一致） */
const steps = [
  {
    title: '1. 启动依赖服务',
    detail: '在仓库根目录执行 .\\scripts\\dev.ps1 start，启动 MySQL(3306) 与 Redis(6379/8001)。'
  },
  {
    title: '2. 启动 AI 服务（Python）',
    detail: 'conda activate verbot 后进入 ai-python，执行 uvicorn app.main:app --reload --port 8000。'
  },
  {
    title: '3. 启动 Java 后端',
    detail: '进入 backend-java，执行 .\\mvnw spring-boot:run，对外提供 HTTP REST(:8080)。'
  },
  {
    title: '4. 启动前端',
    detail: '在前端目录执行 npm install 与 npm run dev，浏览器打开 http://localhost:5173。'
  },
  {
    title: '5. 验证实时通道',
    detail:
      '登录后工作台右上角显示「实时通道在线」，说明已连接 Python 的 WebSocket（ws://localhost:8000/ws/agent_status）。'
  }
]

/** 快捷键说明 */
const shortcuts = [
  { keys: 'Enter', action: '在搜索框、快捷指令框中提交' },
  { keys: 'Esc', action: '关闭弹窗 / 取消计划确认' },
  { keys: 'Ctrl + /', action: 'TODO(P1)：唤起桌面语音助手（全局热键待实现）' }
]

/** 常见问题 */
const faqs = [
  {
    q: '为什么页面没有数据？',
    a: '工作台/列表页的数据全部来自后端真实接口（Java :8080）与实时事件（Python :8000）。若后端未启动、未登录或 Token 失效，页面会显示空态而不使用任何模拟数据。'
  },
  {
    q: '实时状态不更新怎么办？',
    a: '检查右上角「实时通道在线」状态。断开后客户端会按 1s→2s→4s→8s→16s→30s 退避重连，最多 10 次；重连成功后会调用 GET /api/v1/agents/status 做全量恢复。'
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
    q: '机器监听模式在哪里？',
    a: '桌面语音助手页的「机器监听」属于 P5 硬件（ESP32）模式，P0-P4 使用电脑监听平替，接口与硬件均在 P5 启用。'
  }
]
</script>

<template>
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">帮助</h2>
        <p class="verbot-page__subtitle">上手引导、快捷键与常见问题</p>
      </div>
    </div>

    <section class="verbot-card">
      <h3 class="help__section-title">上手引导</h3>
      <el-steps direction="vertical" :active="steps.length" class="help__steps">
        <el-step v-for="step in steps" :key="step.title" :title="step.title" :description="step.detail" />
      </el-steps>
    </section>

    <section class="verbot-card">
      <h3 class="help__section-title">快捷键</h3>
      <el-table :data="shortcuts" empty-text="暂无快捷键">
        <el-table-column prop="keys" label="按键" width="160">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.keys }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="action" label="功能" />
      </el-table>
    </section>

    <section class="verbot-card">
      <h3 class="help__section-title">常见问题（FAQ）</h3>
      <el-collapse>
        <el-collapse-item v-for="item in faqs" :key="item.q" :title="item.q">
          <p class="help__faq-answer">{{ item.a }}</p>
        </el-collapse-item>
      </el-collapse>
    </section>
  </div>
</template>

<style scoped>
.help__section-title {
  margin: 0 0 var(--verbot-space-md);
  font-size: 15px;
  font-weight: 600;
}

.help__steps {
  height: auto;
}

.help__faq-answer {
  margin: 0;
  color: var(--verbot-color-text-secondary);
}
</style>
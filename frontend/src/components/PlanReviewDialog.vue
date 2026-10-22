<script setup lang="ts">
/**
 * 计划确认（plan 模式的会签）。
 *
 * <p>为什么做成全局组件：plan_review 是 WebSocket 事件，用户可能在任何页面。
 * 之前这个弹窗只写在任务页里，于是在工作台新建 plan 任务后，计划到了却没人看见 ——
 * 任务卡在"等待输入"，用户以为系统坏了。</p>
 *
 * <p>形态：制图的**会签栏**。每步一个编号圆，右侧写清要做什么、用哪个工具，
 * 底部两个动作。不做成表格 —— 表格会把"这是一份待签的计划"读成"一堆数据"。</p>
 */
import { computed, ref } from 'vue'
import { useTaskStore } from '@/stores/task'

const task_store = useTaskStore()

const plan = computed(() => task_store.plan_review)

const visible = computed({
  get: () => plan.value !== null,
  set: (v: boolean) => {
    if (!v) task_store.clearPlanReview()
  }
})

const submitting = ref(false)

async function confirm(confirmed: boolean): Promise<void> {
  const pending = plan.value
  if (!pending || submitting.value) return
  submitting.value = true
  try {
    await task_store.confirmPlan(pending.task_id, { confirmed })
    ElMessage.success(confirmed ? '计划已确认，开始执行' : '计划已取消')
    // 拉一次详情：状态章要立刻从「等待输入」变成「执行中」或「已取消」
    await task_store.fetchTaskDetail(pending.task_id).catch(() => undefined)
    await task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
  } catch {
    // 统一错误提示（request.ts）
  } finally {
    submitting.value = false
  }
}

/** 步骤总数（用于编号 N/M） */
const total = computed(() => plan.value?.steps.length ?? 0)
</script>

<template>
  <el-dialog v-model="visible" width="640px" :close-on-click-modal="false">
    <template #header>
      <div class="ph">
        <span class="ph__title">计划确认</span>
        <span v-if="plan" class="ph__no mono">任务 № {{ plan.task_id }}</span>
      </div>
    </template>

    <p class="intro">
      Agent 已生成执行计划。<b>确认</b>后开始逐步执行，<b>取消</b>则终止本次任务。
    </p>

    <div class="plan">
      <div class="plan__head mono">
        <span>执行步骤</span>
        <span>{{ total }} 步</span>
      </div>

      <div
        v-for="(step, i) in plan?.steps ?? []"
        :key="`${step.order}-${i}`"
        class="step"
      >
        <span class="callout" aria-hidden="true">{{ String(i + 1).padStart(2, '0') }}</span>
        <div class="step__body">
          <div class="step__desc">{{ step.description }}</div>
          <div class="step__meta mono">
            <span v-if="step.tool" class="step__tool">{{ step.tool }}</span>
            <span class="step__no">步骤 {{ step.order }} / {{ total }}</span>
          </div>
        </div>
      </div>

      <div v-if="!total" class="plan__empty mono">计划为空（运行时未返回步骤）</div>
    </div>

    <p class="note mono">确认即开始执行；执行中仍可随时停止。</p>

    <template #footer>
      <el-button :disabled="submitting" @click="confirm(false)">取消计划</el-button>
      <el-button type="primary" :loading="submitting" @click="confirm(true)">确认执行</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
/* ---------- 标题 ---------- */
.ph {
  display: flex;
  align-items: baseline;
  gap: 10px;
}
.ph__title {
  font-family: var(--font-latin);
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--text);
}
.ph__no {
  font-size: 10px;
  letter-spacing: 0.04em;
  color: var(--text-4);
}

.intro {
  margin: 0 0 10px;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-2);
}
.intro b {
  font-weight: 600;
  color: var(--text);
}

/* ---------- 计划表 ---------- */
.plan {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
  overflow: hidden;
}
.plan__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 5px 12px;
  background: var(--surface-2);
  border-bottom: 1px solid var(--border);
  font-family: var(--font-cond);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--text-3);
}
.plan__head span:last-child {
  font-family: var(--font-mono);
  letter-spacing: 0;
  color: var(--text-4);
}

.step {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr);
  align-items: flex-start;
  gap: 10px;
  padding: 9px 12px;
  border-top: 1px solid var(--border);
}
.step:first-of-type {
  border-top: none;
}
.step__body {
  min-width: 0;
}
.step__desc {
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--text);
}
.step__meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 3px;
}
.step__tool {
  padding: 0 5px;
  border: 1px solid var(--border);
  border-radius: var(--radius-xs);
  font-size: 9.5px;
  letter-spacing: 0.04em;
  color: var(--accent-text);
}
.step__no {
  font-size: 10px;
  letter-spacing: 0.04em;
  color: var(--text-4);
}

.plan__empty {
  padding: 14px 12px;
  font-size: 11px;
  color: var(--text-3);
}

/* 编号圆：与任务详情的步骤链同一套 */
.callout {
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1.5px solid var(--border-strong);
  border-radius: 50%;
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 600;
  color: var(--text-3);
  flex: none;
}

.note {
  margin: 8px 0 0;
  font-size: 10px;
  letter-spacing: 0.02em;
  color: var(--text-4);
}
</style>

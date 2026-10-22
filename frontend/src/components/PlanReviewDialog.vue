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
  gap: var(--sp-2);
}
.ph__title {
  font-family: var(--font-latin);
  font-size: var(--fs-lg);
  font-weight: var(--fw-semibold);
  color: var(--text);
}
.ph__no {
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-4);
}

.intro {
  margin: 0 0 var(--sp-2);
  font-size: var(--fs-sm);
  line-height: var(--lh-base);
  color: var(--text-2);
}
.intro b {
  font-weight: var(--fw-semibold);
  color: var(--text);
}

/* ---------- 计划表 ---------- */
.plan {
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  overflow: hidden;
}
.plan__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sp-1) var(--sp-3);
  background: var(--surface-2);
  border-bottom: 1px solid var(--border);
  font-family: var(--font-cond);
  /* 「执行步骤」是中文表头，nano 只能留给记号 */
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.08em;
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
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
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
  gap: var(--sp-2);
  margin-top: var(--sp-1);
}
.step__tool {
  padding: 0 var(--sp-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  letter-spacing: 0.04em;
  color: var(--accent-text);
}
.step__no {
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-4);
}

.plan__empty {
  padding: var(--sp-3) var(--sp-3);
  font-size: var(--fs-xs);
  color: var(--text-3);
}

.note {
  margin: var(--sp-2) 0 0;
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text-4);
}
</style>

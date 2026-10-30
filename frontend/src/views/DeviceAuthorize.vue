<script setup lang="ts">
/**
 * 本文件用途：设备授权确认页（T35）
 *
 * 依据契约：contracts/openapi/java-api.yaml
 *   - GET  /api/v1/auth/device/info    （免登录，展示 user_code 状态）
 *   - POST /api/v1/auth/device/approve （需登录，确认授权）
 *
 * 闭环：设备页（/login?mode=device）生成 user_code 并轮询 /device/token；
 * 用户在网页端登录后打开本页确认授权，设备页下一轮轮询即拿到 Token 自动登录。
 *
 * 数据真实性：状态只来自 /device/info 与 /approve 的返回；契约没有「拒绝」接口，
 * 「暂不授权」只停止本次确认，不伪造 denied 状态（见 §C2 说明）。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import {
  approveDevice,
  getDeviceInfo,
  type DeviceInfoData,
  type DeviceStatus
} from '@/api/auth'
import { ApiError, ErrorCode } from '@/api/request'
import PageHeader from '@/components/pages/PageHeader.vue'

const route = useRoute()

const user_code = computed(() => String(route.query.user_code ?? '').trim())
const info = ref<DeviceInfoData | null>(null)
const loading = ref(false)
const approving = ref(false)
const error_msg = ref('')
const cancelled = ref(false)
const remain = ref(0)
let tick: ReturnType<typeof setInterval> | null = null

const STATUS_TEXT: Record<DeviceStatus, string> = {
  pending: '等待确认',
  approved: '已授权',
  denied: '已拒绝',
  expired: '已过期'
}

function stop_countdown(): void {
  if (tick) {
    clearInterval(tick)
    tick = null
  }
}

function start_countdown(seconds: number): void {
  stop_countdown()
  remain.value = Math.max(0, seconds)
  tick = setInterval(() => {
    remain.value = Math.max(0, remain.value - 1)
    if (remain.value === 0) {
      stop_countdown()
      // 只把本地展示切到过期；真实状态仍以服务端为准，刷新会重新读取
      if (info.value && info.value.status === 'pending') {
        info.value = { ...info.value, status: 'expired' }
      }
    }
  }, 1000)
}

function error_message(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === ErrorCode.NOT_FOUND) {
      return '授权码不存在或已过期，请回到设备页重新生成。'
    }
    if (error.code === ErrorCode.UNAUTHORIZED) {
      return '登录已失效，请重新登录后再确认授权。'
    }
    return error.message || '请求失败，请稍后重试'
  }
  return '网络异常，请稍后重试'
}

async function load(): Promise<void> {
  cancelled.value = false
  error_msg.value = ''
  if (!user_code.value) {
    info.value = null
    error_msg.value = '缺少授权码 user_code，请回到设备页重新生成授权码。'
    return
  }
  loading.value = true
  try {
    const data = await getDeviceInfo(user_code.value)
    info.value = data
    if (data.expires_in != null && data.status === 'pending') {
      start_countdown(data.expires_in)
    } else {
      stop_countdown()
    }
  } catch (error) {
    info.value = null
    error_msg.value = error_message(error)
  } finally {
    loading.value = false
  }
}

async function approve(): Promise<void> {
  if (!info.value || approving.value || info.value.status !== 'pending') return
  approving.value = true
  error_msg.value = ''
  try {
    await approveDevice(info.value.user_code)
    stop_countdown()
    info.value = { ...info.value, status: 'approved' }
  } catch (error) {
    error_msg.value = error_message(error)
    // 404 往往意味着状态已变化，重新读一次真状态，避免页面停在旧的 pending
    if (error instanceof ApiError && error.code === ErrorCode.NOT_FOUND) {
      await load()
    }
  } finally {
    approving.value = false
  }
}

function decline(): void {
  // 契约没有「拒绝授权」端点：这里只停止本次确认，不伪造 denied
  cancelled.value = true
  stop_countdown()
}

onMounted(() => {
  void load()
})

onBeforeUnmount(() => {
  stop_countdown()
})
</script>

<template>
  <div class="verbot-page da">
    <PageHeader title="设备授权" desc="用当前网页账号，确认本地设备的一次性登录授权" />

    <section class="da__card">
      <p v-if="loading" class="da__hint">正在读取授权码状态…</p>

      <p v-else-if="error_msg" class="da__error">{{ error_msg }}</p>

      <template v-else-if="info">
        <div class="da__head">
          <span class="da__code">{{ info.user_code }}</span>
          <span class="da__status" :data-status="info.status">
            {{ STATUS_TEXT[info.status] }}
          </span>
        </div>

        <dl class="da__meta">
          <div>
            <dt>客户端</dt>
            <dd>{{ info.client_name || '未知设备' }}</dd>
          </div>
          <div v-if="info.status === 'pending' && !cancelled">
            <dt>剩余有效</dt>
            <dd class="num">{{ remain }} 秒</dd>
          </div>
        </dl>

        <p v-if="cancelled" class="da__hint">
          已取消本次确认。授权码仍在有效期内，设备页会继续等待或到期自动失效。
        </p>
        <p v-else-if="info.status === 'approved'" class="da__hint">
          已授权成功。请回到设备页，本机会在下一轮轮询自动完成登录。
        </p>
        <p v-else-if="info.status === 'denied'" class="da__hint">
          该授权请求已被拒绝，请回到设备页重新生成授权码。
        </p>
        <p v-else-if="info.status === 'expired'" class="da__hint">
          授权码已过期，请回到设备页重新生成。
        </p>
        <p v-else class="da__hint">
          确认后，该设备将使用当前登录账号完成授权。请确认这是你本人发起的请求。
        </p>

        <div class="da__actions">
          <template v-if="info.status === 'pending' && !cancelled">
            <el-button type="primary" :loading="approving" @click="approve">
              确认授权
            </el-button>
            <el-button :disabled="approving" @click="decline">暂不授权</el-button>
          </template>
          <el-button v-else @click="load">刷新状态</el-button>
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.da__card {
  max-width: 560px;
  margin: var(--sp-6, 24px) auto 0;
  padding: var(--sp-6, 24px);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
  background: var(--surface, #262626);
}

.da__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3, 12px);
  margin-bottom: var(--sp-4, 16px);
}

.da__code {
  font-family: var(--font-mono, ui-monospace, Menlo, Consolas, monospace);
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: var(--text, #ececec);
}

.da__status {
  flex: none;
  padding: 2px 10px;
  border-radius: var(--radius-pill, 999px);
  font-size: 12px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  color: var(--text-2, #b4b4b4);
}

.da__status[data-status='pending'] {
  color: var(--st-waiting, #e3a72f);
  border-color: var(--st-waiting, #e3a72f);
}

.da__status[data-status='approved'] {
  color: var(--st-running, #2fd08a);
  border-color: var(--st-running, #2fd08a);
}

.da__status[data-status='denied'],
.da__status[data-status='expired'] {
  color: var(--st-error, #ff5a47);
  border-color: var(--st-error, #ff5a47);
}

.da__meta {
  display: grid;
  gap: var(--sp-2, 8px);
  margin: 0 0 var(--sp-4, 16px);
}

.da__meta > div {
  display: flex;
  gap: var(--sp-3, 12px);
  font-size: 13px;
}

.da__meta dt {
  min-width: 64px;
  color: var(--text-3, #9b9b9b);
}

.da__meta dd {
  margin: 0;
  color: var(--text-2, #b4b4b4);
}

.da__hint {
  margin: 0 0 var(--sp-4, 16px);
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
}

.da__error {
  margin: 0 0 var(--sp-4, 16px);
  font-size: 13px;
  line-height: 1.6;
  color: var(--st-error, #ff5a47);
}

.da__actions {
  display: flex;
  gap: var(--sp-3, 12px);
}
</style>

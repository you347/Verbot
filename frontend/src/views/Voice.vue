<script setup lang="ts">
/**
 * 本文件用途：桌面语音助手页（按键说话、波形、识别文本、播报开关、模式切换）。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 Voice（机器监听为 P5）与第 8 节（ASR/TTS 走 DashScope）
 *   - contracts/ws/events.md 5.6（tts_request 播报请求）
 *   - contracts/mqtt/topics.md（P5 硬件通道，当前不启用）
 * 主要责任：
 *   1. 提供按键说话入口与波形区域；
 *   2. 展示识别文本（P1 接入流式 ASR）；
 *   3. 订阅 tts_request 事件并按播报开关处理；
 *   4. 提供「电脑监听 / 机器监听」模式切换（机器监听 P5 启用，当前禁用）。
 * 说明：ASR 为 DashScope WebSocket 实时流式（qwen-audio-3.1-asr-flash-streaming），
 *   TTS 为 qwen-audio-3.1-tts-flash + 音色 longanwen_v3.1，均由 Python 侧对接；前端仅负责采集与播放。
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { wsClient, type TtsRequestEventData } from '@/ws/client'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()

/** 监听模式：电脑监听（P0-P4）/ 机器监听（P5 硬件） */
const mode = ref<'computer' | 'machine'>('computer')
/** 录音中（真实采集依赖 MediaRecorder，见 TODO） */
const recording = ref(false)
/** 识别文本（ASR 回填） */
const recognized_text = ref('')
/** 播报开关与音量（与个人中心设置同源） */
const tts_enabled = ref(true)
const tts_volume = ref(60)
/** 最近一次收到的播报请求 */
const last_tts = ref<TtsRequestEventData | null>(null)

/** 订阅 tts_request：Python 请求前端播报（events.md 5.6） */
function handle_tts_request(data: TtsRequestEventData): void {
  last_tts.value = data
  if (!tts_enabled.value) return
  // TODO(P1)：接入本地音频播放（按 tts_volume 控制音量）；当前仅记录请求，不播放音频。
}

onMounted(async () => {
  wsClient.on<TtsRequestEventData>('tts_request', handle_tts_request)
  // 读取真实设置，保持播报开关与个人中心一致
  await auth.fetchSettings().catch(() => undefined)
  tts_enabled.value = auth.settings?.tts_enabled ?? true
  tts_volume.value = auth.settings?.tts_volume ?? 60
})

onBeforeUnmount(() => {
  wsClient.off<TtsRequestEventData>('tts_request', handle_tts_request)
})

/** TODO(P1)：接入 MediaRecorder 采集 16kHz 单声道 PCM，经 Python 侧流式 ASR 回填 recognized_text */
function toggle_recording(): void {
  recording.value = !recording.value
  if (recording.value) {
    ElMessage.info('录音采集链路将在 P1 接入（当前不产生音频数据）')
  }
}

/** 播报开关落库（走用户设置部分更新）；el-switch 回传值为联合类型，需归一为布尔 */
async function handle_tts_toggle(value: string | number | boolean): Promise<void> {
  const enabled = Boolean(value)
  tts_enabled.value = enabled
  await auth.updateSettings({ tts_enabled: enabled }).catch(() => undefined)
}

/** 切换监听模式：机器监听属 P5，当前仅提示 */
function handle_mode_change(value: string | number | boolean | undefined): void {
  if (value === 'machine') {
    mode.value = 'computer'
    ElMessage.warning('机器监听属于 P5 硬件阶段（ESP32 + Mosquitto），当前请使用电脑监听')
  }
}
</script>

<template>
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">桌面语音助手</h2>
        <p class="verbot-page__subtitle">
          按住说话 → 流式 ASR 识别 → 下达指令；Agent 状态变化时按设置播报
        </p>
      </div>
    </div>

    <div class="voice__body">
      <!-- 采集区 -->
      <section class="verbot-card voice__capture">
        <h3 class="voice__section-title">语音输入</h3>
        <div class="voice__waveform" :class="{ 'voice__waveform--active': recording }">
          <!-- 波形为静态占位，P1 接入真实音频流后由 Web Audio API 驱动 -->
          <span v-for="index in 24" :key="index" class="voice__bar" />
        </div>
        <el-button
          class="voice__talk"
          size="large"
          :type="recording ? 'danger' : 'primary'"
          @click="toggle_recording"
        >
          {{ recording ? '停止录音' : '按住说话' }}
        </el-button>
        <p class="voice__hint">TODO(P1)：ASR 流式识别接入后，识别文本将实时显示在右侧。</p>
      </section>

      <!-- 识别与播报设置 -->
      <section class="verbot-card voice__panel">
        <h3 class="voice__section-title">识别文本</h3>
        <el-input
          v-model="recognized_text"
          type="textarea"
          :rows="5"
          placeholder="识别结果将显示在此处（P1 接入流式 ASR）"
        />

        <el-divider />

        <h3 class="voice__section-title">播报设置</h3>
        <div class="voice__setting-row">
          <span>语音播报</span>
          <el-switch :model-value="tts_enabled" @change="handle_tts_toggle" />
        </div>
        <div class="voice__setting-row">
          <span>播报音量</span>
          <el-slider v-model="tts_volume" :min="0" :max="100" class="voice__slider" />
        </div>

        <el-divider />

        <h3 class="voice__section-title">监听模式</h3>
        <el-radio-group v-model="mode" @change="handle_mode_change">
          <el-radio-button value="computer">电脑监听</el-radio-button>
          <el-radio-button value="machine">机器监听（P5）</el-radio-button>
        </el-radio-group>

        <div v-if="last_tts" class="voice__last-tts">
          <el-tag size="small" effect="plain">最近播报请求</el-tag>
          <span class="voice__last-tts-text">{{ last_tts.text }}</span>
        </div>
        <p v-else class="voice__hint">尚未收到 tts_request 播报请求。</p>
      </section>
    </div>
  </div>
</template>

<style scoped>
.voice__body {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--verbot-space-lg);
  align-items: start;
}

.voice__section-title {
  margin: 0 0 var(--verbot-space-md);
  font-size: 15px;
  font-weight: 600;
}

.voice__capture {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--verbot-space-md);
}

.voice__waveform {
  display: flex;
  align-items: center;
  gap: 4px;
  height: 90px;
  width: 100%;
  justify-content: center;
  background: var(--verbot-color-bg);
  border-radius: var(--verbot-radius-md);
}

.voice__bar {
  width: 4px;
  height: 14px;
  border-radius: 2px;
  background: #c7ccd8;
}

.voice__waveform--active .voice__bar {
  background: var(--verbot-color-primary);
}

.voice__talk {
  width: 220px;
}

.voice__hint {
  margin: 0;
  color: var(--verbot-color-text-secondary);
  font-size: 12px;
  text-align: center;
}

.voice__setting-row {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-md);
  margin-bottom: var(--verbot-space-sm);
}

.voice__slider {
  flex: 1;
  margin-left: var(--verbot-space-md);
}

.voice__last-tts {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
  margin-top: var(--verbot-space-md);
}

.voice__last-tts-text {
  font-size: 13px;
}

@media (max-width: 1080px) {
  .voice__body {
    grid-template-columns: 1fr;
  }
}
</style>
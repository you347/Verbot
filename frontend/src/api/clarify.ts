/**
 * 本文件用途：SE-6F clarify resume HTTP 封装（SE-0 冻结端点）。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml `POST /api/v1/tasks/{task_id}/clarify`
 *     （operationId taskClarifyResume；body resume_token 必填 / slot_patch? / other_text? / skip 默认 false；
 *      200 → {ok, card_version, new_intents?}；404 任务不存在；409 resume_token 失效或卡已 superseded|expired）；
 *   - ADR D58（§16.8）/ SE-0 动作 2/3；ADR §七 R11（wire snake_case，客户端 camelCase 由边界映射）。
 * 主要责任：
 *   1. 唯一出口：postClarify(taskId, {resumeToken, slotPatch, otherText, skip})；
 *   2. 复用 api/request 的 Bearer 鉴权 / 统一错误码 / 静默续期；
 *   3. camelCase → snake_case 由 buildClarifyPayload 纯函数完成（可单测），本文件不造第二套映射。
 * 边界：不新增 WS 事件；不 append 消息；不在此做幂等（权威幂等在 SE-6B Redis，客户端去重在 clarifyResume）。
 */
import { http, type RequestOptions } from './request'
import {
  buildClarifyPayload,
  type ClarifyResumeWireData,
  type ClarifySubmitInput
} from '@/utils/clarifyResume'

/** resume 响应 data（wire 原样；映射为 camelCase 用 mapClarifyResult） */
export type ClarifyResumeData = ClarifyResumeWireData

/**
 * 提交澄清卡续跑。
 *
 * @param task_id 澄清卡所属任务（conversation_message.task_id）
 * @param body    客户端入参（camelCase；内部映射 wire snake_case）
 * @param options 默认 silent：错误由 ClarifyCard 内联显示，不弹全局消息（避免 console 噪音）
 * @throws ApiError code=40001/40401/40901/50001 等（契约错误码族）
 */
export function postClarify(
  task_id: number,
  body: ClarifySubmitInput,
  options: RequestOptions = { silent: true }
): Promise<ClarifyResumeData> {
  if (!Number.isFinite(task_id) || task_id <= 0) {
    return Promise.reject(new Error('clarify 提交缺少有效 task_id'))
  }
  return http.post<ClarifyResumeData>(
    `/api/v1/tasks/${task_id}/clarify`,
    buildClarifyPayload(body),
    options
  )
}
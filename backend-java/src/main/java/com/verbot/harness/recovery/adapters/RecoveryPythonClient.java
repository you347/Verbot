package com.verbot.harness.recovery.adapters;

/**
 * Python 恢复内部接口客户端（H3-02 执行层）。
 *
 * <p>两个动作都以 {@code X-Internal-Key} 走 localhost 内部通道：</p>
 * <ul>
 *   <li>{@code GET /api/v1/internal/tasks/{task_id}/recovery/checkpoint}：只读 checkpoint
 *       短视图；</li>
 *   <li>{@code POST /api/v1/internal/tasks/{task_id}/recovery/rehang}：仅
 *       {@code waiting_input_rehang}，重发 plan/clarify 卡并置 waiting_input；不 resume、
 *       不执行工具。</li>
 * </ul>
 *
 * <p>失败必须显式抛出（不静默、不伪造成功）；实现方不得记录正文/密钥。</p>
 */
public interface RecoveryPythonClient {

    /**
     * 读取 checkpoint 短视图。
     *
     * @return checkpoint 不存在（HTTP 404）时返回 {@code null}；其它失败抛业务异常
     */
    RecoveryCheckpointView fetchCheckpoint(long taskId, String sourceRunId);

    /**
     * 请求 Python 重新挂起（plan/clarify）。
     *
     * @throws com.verbot.common.exception.BusinessException 非 2xx 或无法连接
     */
    void rehang(long taskId, String sourceRunId, String targetRunId,
                String recoveryId, String policy);
}
package com.verbot.internal.service;

import com.verbot.internal.dto.WakeExecuteData;
import com.verbot.internal.dto.WakeExecuteRequest;

/**
 * 唤醒回落内部通道服务。
 *
 * <p>用途：Python 全局唤醒守护进程识别指令后，经内部通道在指定用户名下建任务并立即派发。</p>
 *
 * <p>鉴权边界：来源可信性由 {@code X-Internal-Key} 拦截器保证；本层只负责
 * user 存在性与 agent 归属校验，不做用户侧二次认证。</p>
 */
public interface InternalWakeService {

    /**
     * 以 {@code user_id} 身份建任务并立即下发执行。
     *
     * @param request 建任务参数（agent / 输入文本 / 工作区 / 会话）
     * @return 任务 ID 与状态（固定 {@code executing}）
     */
    WakeExecuteData execute(WakeExecuteRequest request);
}
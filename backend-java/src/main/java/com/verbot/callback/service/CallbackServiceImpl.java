package com.verbot.callback.service;

import com.verbot.callback.dto.CallbackConversationRequest;
import com.verbot.callback.dto.CallbackMemoryRequest;
import com.verbot.callback.dto.CallbackNotificationRequest;
import com.verbot.callback.dto.CallbackOutputRequest;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import org.springframework.stereotype.Service;

import java.util.Map;

/**
 * Python -> Java 回调服务实现（骨架）。
 *
 * <p>用途：实现 {@link CallbackService}。所有回调落库逻辑为 P0 骨架，
 * 方法体标 TODO(P1) 并抛出统一业务异常，未写入任何伪造数据。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十五节（tag: callback）。</p>
 *
 * <p>实现提示（供 P1 接手）：</p>
 * <ul>
 *   <li>落库目标表依次为：{@code tasks} / {@code task_steps} / {@code conversation_logs} /
 *       {@code outputs} / {@code notifications} / {@code global_memories}；</li>
 *   <li>字段与列名的对应见 {@code database/schema.sql}；</li>
 *   <li>写库前需校验关联实体的归属（user_id / agent_id / task_id 一致性），
 *       禁止跨用户写入；</li>
 *   <li>本模块已由 X-Internal-Key 拦截器保证来源可信，Service 内无需再做身份认证。</li>
 * </ul>
 */
@Service
public class CallbackServiceImpl implements CallbackService {

    @Override
    public void callbackTaskStatus(Long taskId, Map<String, Object> body) {
        // TODO(P1): 解析 body（schema 待契约补齐）-> 更新 tasks 的 status / result_summary /
        //  TODO(P1): error_message / retry_count / started_at / completed_at。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 回调任务状态落库待实现（写 tasks）");
    }

    @Override
    public void callbackTaskStep(Long taskId, Map<String, Object> body) {
        // TODO(P1): 解析 body（schema 待契约补齐）-> 写入 task_steps（step_order/description/
        //  TODO(P1): tool_used/input_params/output_result/status/duration_ms）。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 回调任务步骤落库待实现（写 task_steps）");
    }

    @Override
    public void callbackConversation(CallbackConversationRequest request) {
        // TODO(P1): 写入 conversation_logs（user_id/agent_id/task_id/role/content/token_count/metadata）。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 回调对话日志落库待实现（写 conversation_logs）");
    }

    @Override
    public void callbackOutput(CallbackOutputRequest request) {
        // TODO(P1): 写入 outputs（user_id/agent_id/task_id/file_name/file_type/file_path/file_size）。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 回调产出文件落库待实现（写 outputs）");
    }

    @Override
    public void callbackNotification(CallbackNotificationRequest request) {
        // TODO(P1): 写入 notifications（user_id/type/title/content/agent_id/task_id）。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 回调通知落库待实现（写 notifications）");
    }

    @Override
    public void callbackMemory(CallbackMemoryRequest request) {
        // TODO(P1): 写入 global_memories（user_id/category/content/source=ai_extracted）。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 回调全局记忆落库待实现（写 global_memories）");
    }
}
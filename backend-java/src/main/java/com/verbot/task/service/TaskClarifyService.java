package com.verbot.task.service;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.ClarifyResumeRequest;
import com.verbot.task.dto.response.ClarifyResumeData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

/**
 * 澄清卡续跑（clarify resume）的转发服务 —— 契约 {@code POST /api/v1/tasks/{task_id}/clarify}。
 *
 * <p>依据：{@code contracts/openapi/java-api.yaml} / {@code python-internal.yaml}（SE-0 契约冻结，
 * ADR **D58** §16.8）、{@code doc/电子规划/se/cards/SE-6B-CLARIFY-BE.md} 动作 3。</p>
 *
 * <p><b>职责边界</b>：只做「归属校验 + 原样转发」。幂等（{@code clarify:resume:{resume_token}}
 * SETNX + TTL 7d）、轮数上限、三层记忆回写全在 Python（D58：幂等键**写读均 Python，Java 只转发**）；
 * Java 不写任何 clarify 专属业务列（零新 DB 列）。</p>
 *
 * <p><b>为什么先校验归属</b>：Python 信任内部通道传来的 {@code task_id}，若这里不校验，
 * 任何人拿到别人的 task_id 就能替对方续跑澄清卡（与 {@code submitPermission} 同一处置）。</p>
 *
 * <p><b>错误码</b>（沿用既有族，不扩充码表）：任务不存在/越权 → 40401；
 * 上游 409（token 失效 / 卡已 superseded|expired）→ 40901（HTTP 409）；
 * 其余上游异常 → 50001。</p>
 */
@Service
public class TaskClarifyService {

    private static final Logger log = LoggerFactory.getLogger(TaskClarifyService.class);

    private final TaskMapper taskMapper;

    private final ClarifyPythonClient clarifyPythonClient;

    public TaskClarifyService(TaskMapper taskMapper, ClarifyPythonClient clarifyPythonClient) {
        this.taskMapper = taskMapper;
        this.clarifyPythonClient = clarifyPythonClient;
    }

    /**
     * 澄清卡续跑（生产入口：登录态 userId 由 Sa-Token 注入）。
     *
     * @param taskId  任务 ID
     * @param request 续跑请求体（resume_token 必填）
     * @return {@code {ok, card_version, new_intents?}}；同 token 重复提交返回首次结果
     */
    public ClarifyResumeData submitClarify(long taskId, ClarifyResumeRequest request) {
        return submitClarify(requireLoginUserId(), taskId, request);
    }

    /**
     * 澄清卡续跑（显式 userId，便于单测；生产由上方方法注入登录态）。
     *
     * @param userId  当前登录用户
     * @param taskId  任务 ID
     * @param request 续跑请求体
     */
    ClarifyResumeData submitClarify(long userId, long taskId, ClarifyResumeRequest request) {
        Task task = findOwnedTask(userId, taskId);
        ClarifyPythonClient.ClarifyPayload payload = new ClarifyPythonClient.ClarifyPayload(
                request.getResumeToken() == null ? null : request.getResumeToken().trim(),
                // session_id 必带（python-internal.yaml）：续跑必须回到挂起时的 thread（D56）。
                // 历史任务 session_id 为空时传空串，Python 按 legacy 规则拼 thread_id。
                task.getSessionId() == null ? "" : task.getSessionId(),
                request.getSlotPatch(),
                request.getOtherText(),
                // 契约 default=false：null 视为不跳过
                Boolean.TRUE.equals(request.getSkip()));
        ClarifyResumeData data = clarifyPythonClient.submitClarify(taskId, payload);
        log.info("澄清卡续跑已转发：task_id={} skip={} hasPatch={} hasOtherText={}",
                taskId, payload.skip(), payload.slotPatch() != null && !payload.slotPatch().isEmpty(),
                payload.otherText() != null && !payload.otherText().isBlank());
        return data != null ? data : new ClarifyResumeData(Boolean.TRUE, null, null);
    }

    /**
     * 任务归属校验（多用户隔离）：不存在 / 已删除 / 越权统一 40401（不泄漏他人任务是否存在）。
     */
    private Task findOwnedTask(long userId, long taskId) {
        Task task = taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .last("LIMIT 1"));
        if (task == null) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        return task;
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}
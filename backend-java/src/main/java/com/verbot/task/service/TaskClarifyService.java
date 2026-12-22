package com.verbot.task.service;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;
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

import java.time.LocalDateTime;
import java.util.Map;
import java.util.regex.Pattern;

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
        // Plan 只读任务：用户在澄清卡上明确选择「确认执行 / 切回执行模式」时，
        // 先把任务切回执行模式（Java DB + Python 运行期覆盖），再转发作答。
        // 2026-12-22 P1-C 验收任务 15：Plan 任务确认执行后仍被只读门禁拒绝。
        if ("plan".equalsIgnoreCase(task.getCommandMode()) && confirmsExecution(request)) {
            switchPlanTaskToGoal(userId, taskId);
        }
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

    /** 明确的「切回执行 / 确认按计划执行」表述；否定/仅调研表述优先排除。 */
    private static final Pattern NEGATIVE_SWITCH = Pattern.compile(
            "(不|别|暂不|先不|不要|无需|不需要)(切回|切换|确认执行|执行|按计划|写入)|"
                    + "(仅|只)(做)?(调研|计划|只读)|先看计划|不写入");
    private static final Pattern EXECUTE_SWITCH = Pattern.compile(
            "切回执行|切换回?执行|切换为?执行|改为执行|切到执行|执行模式(继续|执行|写入)?|"
                    + "确认执行|按(此|该)?计划执行|继续按计划|按计划写入|执行计划|继续执行计划|直接执行");

    /** 包级可见纯函数：判断澄清作答是否明确表达「确认执行 / 切回执行模式」。 */
    static boolean confirmsExecution(ClarifyResumeRequest request) {
        if (request == null) return false;
        StringBuilder text = new StringBuilder();
        if (request.getOtherText() != null) text.append(request.getOtherText()).append('\n');
        if (request.getSlotPatch() != null) {
            for (Map.Entry<String, Object> entry : request.getSlotPatch().entrySet()) {
                if (entry.getValue() != null) text.append(entry.getValue()).append('\n');
            }
        }
        String joined = text.toString().trim();
        if (joined.isEmpty()) return false;
        if (NEGATIVE_SWITCH.matcher(joined).find()) return false;
        return EXECUTE_SWITCH.matcher(joined).find();
    }

    private void switchPlanTaskToGoal(long userId, long taskId) {
        LocalDateTime now = LocalDateTime.now();
        // 使用字符串列 UpdateWrapper（不依赖 Lambda TableInfo 缓存；纯 Mockito 单测也可运行）
        int updated = taskMapper.update(null, new UpdateWrapper<Task>()
                .eq("id", taskId)
                .eq("user_id", userId)
                .eq("command_mode", "plan")
                .set("command_mode", "goal")
                .set("updated_at", now));
        if (updated <= 0) {
            return;
        }
        try {
            clarifyPythonClient.switchTaskMode(taskId, "goal");
        } catch (RuntimeException ex) {
            // Python 运行期覆盖未生效：回滚 DB 模式，避免「DB=goal 但循环仍只读」的假切换
            taskMapper.update(null, new UpdateWrapper<Task>()
                    .eq("id", taskId)
                    .eq("user_id", userId)
                    .set("command_mode", "plan")
                    .set("updated_at", LocalDateTime.now()));
            log.warn("Plan→Goal 模式切换下发 Python 失败，已回滚 DB：task_id={} error={}",
                    taskId, ex.getClass().getSimpleName());
            throw ex;
        }
        log.info("Plan 任务切回执行模式：task_id={} userId={}", taskId, userId);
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
package com.verbot.autonomy.trigger.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.trigger.mapper.AutonomyTriggerMapper;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.TaskRunService;
import com.verbot.task.service.TaskService;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import java.util.Objects;
import java.util.Set;

/**
 * 自主任务启动器（K2-TRIGGER · AA-15/AA-09 执行切片）。
 *
 * <p><b>唯一执行通道</b>：复用 {@link TaskService#create(long, TaskCreateRequest)} 与
 * {@link TaskService#execute(long, long)}，不新建执行器、不直连 Python；任务归属/配额/
 * workspace 边界仍由 TaskService 统一校验。先绑定目标再派发，使无槽排队和重试也能继承来源。</p>
 *
 * <p><b>可执行条件</b>：{@code verbot.autonomy.execution.enabled=true} 且目标为 active、
 * 有 {@code agent_id}、Agent 属于同一用户且未删除、Agent 配置了非空 workspace。
 * 任一不满足 → {@link LaunchResult#launched()} 为 false，由调度器降级 PROPOSE。</p>
 *
 * <p><b>追溯</b>：任务创建后回填最近一次 run 的
 * {@code goal_id/trigger_type='autonomy'/autonomy_level}，并把
 * {@code agent_goals.current_task_id} 指向新任务。<b>不改 task_runs 状态机</b>。</p>
 *
 * <p><b>重复事件不重复任务</b>：目标已有非终态 current_task 时直接复用该 task_id，
 * 不再次调用 TaskService；配合 inbox dedupe_key 与 outbox dedupe_key 形成三层幂等。
 * 任务已终态（done/error/cancelled）才允许为新事件创建下一个任务。</p>
 *
 * <p><b>失败降级</b>：TaskService 抛出的运行时异常被收敛为 {@code launch_failed}，
 * 不向上抛出；调度器据此生成同 goal 唯一的 proposal 并记录原因。</p>
 */
@Component
public class AutonomyTaskLauncher {

    private static final Logger log = LoggerFactory.getLogger(AutonomyTaskLauncher.class);

    public static final String TRIGGER_TYPE_AUTONOMY = "autonomy";

    public static final String REASON_LAUNCHED = "created";

    public static final String REASON_REUSED = "reused_active_task";

    public static final String REASON_EXECUTION_DISABLED = "execution_disabled";

    public static final String REASON_NO_GOAL = "no_goal";

    public static final String REASON_GOAL_NOT_ACTIVE = "goal_not_active";

    public static final String REASON_NO_AGENT = "no_agent";

    public static final String REASON_NO_WORKSPACE = "no_workspace";

    public static final String REASON_LAUNCH_FAILED = "launch_failed";

    private static final Set<String> TERMINAL_TASK_STATUSES =
            Set.of("done", "error", "cancelled");

    private static final int MAX_ERROR_CHARS = 200;

    private static final String INPUT_TYPE_TEXT = "text";

    private static final String COMMAND_MODE_GOAL = "goal";

    private final AutonomyProperties properties;

    private final AgentMapper agentMapper;

    private final TaskMapper taskMapper;

    private final TaskService taskService;

    private final TaskRunService taskRunService;

    private final AutonomyTriggerMapper triggerMapper;

    public AutonomyTaskLauncher(AutonomyProperties properties,
                                AgentMapper agentMapper,
                                TaskMapper taskMapper,
                                TaskService taskService,
                                TaskRunService taskRunService,
                                AutonomyTriggerMapper triggerMapper) {
        this.properties = properties;
        this.agentMapper = agentMapper;
        this.taskMapper = taskMapper;
        this.taskService = taskService;
        this.taskRunService = taskRunService;
        this.triggerMapper = triggerMapper;
    }

    /**
     * 尝试为目标创建/复用自主任务（同步、可测试，不向外抛业务异常）。
     *
     * @param goal 调度器已评估通过的目标（可为 null）
     * @return 启动结果；{@code launched=false} 时 {@code reasonCode} 供降级提案记录
     */
    public LaunchResult launch(AgentGoal goal) {
        if (!properties.getExecution().isEnabled()) {
            return LaunchResult.notExecutable(REASON_EXECUTION_DISABLED);
        }
        if (goal == null || goal.getId() == null || goal.getUserId() == null) {
            return LaunchResult.notExecutable(REASON_NO_GOAL);
        }
        if (!"active".equalsIgnoreCase(goal.getStatus())) {
            return LaunchResult.notExecutable(REASON_GOAL_NOT_ACTIVE);
        }
        if (goal.getAgentId() == null) {
            return LaunchResult.notExecutable(REASON_NO_AGENT);
        }
        Agent agent = findOwnedAgent(goal.getUserId(), goal.getAgentId());
        if (agent == null) {
            return LaunchResult.notExecutable(REASON_NO_AGENT);
        }
        String workspace = agent.getWorkspacePath() == null
                ? null : agent.getWorkspacePath().trim();
        if (!StringUtils.hasText(workspace)) {
            return LaunchResult.notExecutable(REASON_NO_WORKSPACE);
        }

        Task active = findActiveCurrentTask(goal);
        if (active != null) {
            log.info("自主任务复用（目标已有进行中任务）：goal_id={} task_id={}",
                    goal.getId(), active.getId());
            return LaunchResult.launched(active.getId(), REASON_REUSED);
        }

        TaskCreateRequest request = new TaskCreateRequest();
        request.setAgentId(agent.getId());
        request.setInputText(composeInputText(goal));
        request.setInputType(INPUT_TYPE_TEXT);
        request.setCommandMode(COMMAND_MODE_GOAL);
        request.setWorkspacePath(workspace);

        long taskId = 0L;
        try {
            TaskCreateData created = taskService.create(goal.getUserId(), request);
            taskId = created.getTaskId();
            int linked = triggerMapper.updateCurrentTask(goal.getId(), goal.getUserId(), taskId);
            if (linked != 1) {
                log.warn("自主任务目标绑定失败：goal_id={} task_id={} user_id={} rows={}",
                        goal.getId(), taskId, goal.getUserId(), linked);
            }
            taskService.execute(goal.getUserId(), taskId);
        } catch (RuntimeException e) {
            if (taskId > 0) {
                annotateTrace(goal, taskId);
            }
            log.warn("自主任务创建或派发失败，等待调度器降级 PROPOSE：goal_id={} user_id={} reason={}",
                    goal.getId(), goal.getUserId(), errorSummary(e));
            return LaunchResult.failedTask(taskId, REASON_LAUNCH_FAILED, errorSummary(e));
        }

        annotateTrace(goal, taskId);
        log.info("自主任务已创建：goal_id={} task_id={} agent_id={} user_id={}",
                goal.getId(), taskId, agent.getId(), goal.getUserId());
        return LaunchResult.launched(taskId, REASON_LAUNCHED);
    }

    private Agent findOwnedAgent(long userId, long agentId) {
        return agentMapper.selectOne(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false)
                .last("LIMIT 1"));
    }

    /** 目标当前任务：存在、属同一用户、未删且未终态 → 复用；其它情况允许新建。 */
    private Task findActiveCurrentTask(AgentGoal goal) {
        Long currentTaskId = goal.getCurrentTaskId();
        if (currentTaskId == null || currentTaskId < 1) {
            return null;
        }
        Task task = taskMapper.selectById(currentTaskId);
        if (task == null
                || !Objects.equals(task.getUserId(), goal.getUserId())
                || Objects.equals(task.getIsDeleted(), 1)
                || TERMINAL_TASK_STATUSES.contains(task.getStatus())) {
            return null;
        }
        return task;
    }

    /** 任务输入：目标标题 + 目标描述 + 成功标准（TaskService 从首行派生 title）。 */
    private String composeInputText(AgentGoal goal) {
        StringBuilder text = new StringBuilder();
        if (StringUtils.hasText(goal.getTitle())) {
            text.append(goal.getTitle().trim());
        }
        if (StringUtils.hasText(goal.getObjective())) {
            if (text.length() > 0) {
                text.append("\n\n");
            }
            text.append("目标：").append(goal.getObjective().trim());
        }
        if (StringUtils.hasText(goal.getSuccessCriteria())) {
            if (text.length() > 0) {
                text.append("\n\n");
            }
            text.append("成功标准：").append(goal.getSuccessCriteria().trim());
        }
        if (text.length() == 0) {
            text.append("推进自主目标 #").append(goal.getId());
        }
        return text.toString();
    }

    /** 回填 run 追溯与 goal.current_task_id（best-effort：失败只记日志，不影响已创建任务）。 */
    private void annotateTrace(AgentGoal goal, long taskId) {
        try {
            taskRunService.annotateLatestRun(taskId, goal.getId(), TRIGGER_TYPE_AUTONOMY,
                    goal.getAutonomyLevel());
        } catch (RuntimeException e) {
            log.warn("回填 task_runs.goal_id 失败：task_id={} goal_id={} reason={}",
                    taskId, goal.getId(), e.getMessage());
        }
        try {
            triggerMapper.updateCurrentTask(goal.getId(), goal.getUserId(), taskId);
        } catch (RuntimeException e) {
            log.warn("回填 agent_goals.current_task_id 失败：task_id={} goal_id={} reason={}",
                    taskId, goal.getId(), e.getMessage());
        }
    }

    private static String errorSummary(Throwable error) {
        String message = error.getClass().getSimpleName();
        if (error.getMessage() != null && !error.getMessage().isBlank()) {
            message = message + ": " + error.getMessage().replaceAll("\\s+", " ").trim();
        }
        return message.length() <= MAX_ERROR_CHARS
                ? message : message.substring(0, MAX_ERROR_CHARS);
    }

    /**
     * 启动结果。
     *
     * @param launched   true=可执行且任务已创建或已复用
     * @param taskId     任务 ID（launched=true 时非空）
     * @param reasonCode 稳定短码：created/reused_active_task/execution_disabled/no_goal/
     *                   goal_not_active/no_agent/no_workspace/launch_failed
     * @param error      失败摘要（仅 launch_failed；≤200 字符）
     */
    public record LaunchResult(boolean launched, Long taskId, String reasonCode, String error) {

        public static LaunchResult launched(long taskId, String reasonCode) {
            return new LaunchResult(true, taskId, reasonCode, null);
        }

        public static LaunchResult notExecutable(String reasonCode) {
            return new LaunchResult(false, null, reasonCode, null);
        }

        public static LaunchResult failed(String reasonCode, String error) {
            return new LaunchResult(false, null, reasonCode, error);
        }

        public static LaunchResult failedTask(long taskId, String reasonCode, String error) {
            return new LaunchResult(false, taskId > 0 ? taskId : null, reasonCode, error);
        }
    }
}
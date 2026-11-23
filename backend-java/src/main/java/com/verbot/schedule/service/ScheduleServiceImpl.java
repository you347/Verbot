package com.verbot.schedule.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.schedule.dto.ScheduledTaskCreateRequest;
import com.verbot.schedule.dto.ScheduledTaskItem;
import com.verbot.schedule.dto.ScheduledTaskUpdateRequest;
import com.verbot.schedule.entity.ScheduledTask;
import com.verbot.schedule.mapper.ScheduledTaskMapper;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.service.TaskService;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.DayOfWeek;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.util.List;

/**
 * 定时任务实现。
 *
 * <p>设计要点：</p>
 * <ul>
 *   <li>定时任务只存模板，运行时生成真实 {@code tasks} 记录 —— 执行历史、简报、产出都在原有链路里；</li>
 *   <li>派发失败仍推进 {@code next_run_at}：否则一个坏任务会每分钟重试、刷屏日志；</li>
 *   <li>派发结果（succeeded/failed + 错误摘要 + 尝试时间）写到 {@code scheduled_tasks}
 *       的 last_status/last_error/last_attempt_at，用户可见（WB-4）；</li>
 *   <li>暂停后恢复不补跑：错过的次数直接跳过，补跑一堆过期任务比不跑更危险；</li>
 *   <li>手动 run-now 与自动派发共用 {@code next_run_at} CAS：同一个到期点只有一个执行者。</li>
 * </ul>
 */
@Service
public class ScheduleServiceImpl implements ScheduleService {

    private static final Logger log = LoggerFactory.getLogger(ScheduleServiceImpl.class);

    private static final int MIN_INTERVAL_MINUTES = 5;

    private static final int MAX_DUE_PER_TICK = 20;

    /** 最近一次派发结果（scheduled_tasks.last_status，WB-4）。 */
    static final String STATUS_SUCCEEDED = "succeeded";

    static final String STATUS_FAILED = "failed";

    /** scheduled_tasks.last_error 为 VARCHAR(500)：超出按字符截断，不截半字符。 */
    static final int MAX_ERROR_CHARS = 500;

    private final ScheduledTaskMapper scheduleMapper;

    private final AgentMapper agentMapper;

    private final TaskService taskService;

    public ScheduleServiceImpl(ScheduledTaskMapper scheduleMapper,
                               AgentMapper agentMapper,
                               TaskService taskService) {
        this.scheduleMapper = scheduleMapper;
        this.agentMapper = agentMapper;
        this.taskService = taskService;
    }

    @Override
    public List<ScheduledTaskItem> list() {
        long userId = requireLoginUserId();
        return scheduleMapper.selectList(Wrappers.<ScheduledTask>lambdaQuery()
                        .eq(ScheduledTask::getUserId, userId)
                        .orderByDesc(ScheduledTask::getCreatedAt))
                .stream().map(this::toItem).toList();
    }

    @Override
    @Transactional
    public ScheduledTaskItem create(ScheduledTaskCreateRequest request) {
        long userId = requireLoginUserId();
        requireOwnedAgent(userId, request.agentId());

        LocalDateTime now = LocalDateTime.now();
        ScheduledTask task = new ScheduledTask();
        task.setUserId(userId);
        task.setName(request.name().trim());
        task.setAgentId(request.agentId());
        task.setInputText(request.inputText());
        task.setCommandMode(normalizeMode(request.commandMode()));
        task.setWorkspacePath(request.workspacePath());
        task.setTokenBudget(request.tokenBudget());
        task.setScheduleKind(request.scheduleKind());
        task.setScheduleHour(request.scheduleHour());
        task.setScheduleMinute(request.scheduleMinute() == null ? 0 : request.scheduleMinute());
        task.setScheduleWeekday(request.scheduleWeekday());
        task.setIntervalMinutes(request.intervalMinutes());
        task.setEnabled(request.enabled() == null || request.enabled());
        task.setRunCount(0);
        task.setNextRunAt(computeNext(task, now));
        task.setCreatedAt(now);
        task.setUpdatedAt(now);
        scheduleMapper.insert(task);
        return toItem(task);
    }

    @Override
    @Transactional
    public ScheduledTaskItem update(long id, ScheduledTaskUpdateRequest request) {
        long userId = requireLoginUserId();
        ScheduledTask task = findOwned(id, userId);

        if (request.name() != null) {
            task.setName(request.name().trim());
        }
        if (request.inputText() != null) {
            task.setInputText(request.inputText());
        }
        if (request.commandMode() != null) {
            task.setCommandMode(normalizeMode(request.commandMode()));
        }
        if (request.workspacePath() != null) {
            task.setWorkspacePath(request.workspacePath());
        }
        if (request.tokenBudget() != null) {
            task.setTokenBudget(request.tokenBudget() > 0 ? request.tokenBudget() : null);
        }
        boolean scheduleChanged = false;
        if (request.scheduleKind() != null) {
            task.setScheduleKind(request.scheduleKind());
            scheduleChanged = true;
        }
        if (request.scheduleHour() != null) {
            task.setScheduleHour(request.scheduleHour());
            scheduleChanged = true;
        }
        if (request.scheduleMinute() != null) {
            task.setScheduleMinute(request.scheduleMinute());
            scheduleChanged = true;
        }
        if (request.scheduleWeekday() != null) {
            task.setScheduleWeekday(request.scheduleWeekday());
            scheduleChanged = true;
        }
        if (request.intervalMinutes() != null) {
            task.setIntervalMinutes(Math.max(MIN_INTERVAL_MINUTES, request.intervalMinutes()));
            scheduleChanged = true;
        }
        boolean enableChanged = false;
        if (request.enabled() != null && !request.enabled().equals(task.getEnabled())) {
            task.setEnabled(request.enabled());
            enableChanged = true;
        }

        // 规则变了或从暂停恢复：按当前时间重算下一次，不补跑历史
        if (scheduleChanged || (enableChanged && Boolean.TRUE.equals(task.getEnabled()))) {
            task.setNextRunAt(computeNext(task, LocalDateTime.now()));
        }
        task.setUpdatedAt(LocalDateTime.now());
        scheduleMapper.updateById(task);
        return toItem(task);
    }

    @Override
    @Transactional
    public void delete(long id) {
        long userId = requireLoginUserId();
        findOwned(id, userId);
        scheduleMapper.deleteById(id);
    }

    @Override
    @Transactional
    public ScheduledTaskItem runNow(long id) {
        long userId = requireLoginUserId();
        ScheduledTask task = findOwned(id, userId);
        LocalDateTime now = LocalDateTime.now().withNano(0);
        // 与自动派发共用同一 next_run_at CAS：到期点只允许一个执行者（手动或自动），
        // 认领失败说明别的实例/扫描器已在派发，本次不重复建任务。
        boolean due = task.getNextRunAt() != null && !task.getNextRunAt().isAfter(now);
        LocalDateTime nextRunAt = due ? computeNext(task, now) : task.getNextRunAt();
        if (!claimForRunNow(task, nextRunAt, now)) {
            throw new BusinessException(ResultCode.TOO_MANY_REQUESTS,
                    "该定时任务刚被自动派发认领，本次未重复运行，请稍后查看任务列表");
        }

        long taskId;
        try {
            taskId = dispatch(task);
        } catch (RuntimeException e) {
            // 与原语义一致：立即运行失败不改变计划（认领时已推进），但本次失败必须可见；
            // 不向外抛：抛出会回滚本次失败记录，用户只能看到错误而看不到行内状态。
            recordFailure(task, e);
            log.warn("定时任务立即运行失败：schedule_id={} name={} reason={}",
                    task.getId(), task.getName(), e.getMessage());
            return toItem(task);
        }
        finishRun(task, taskId);
        log.info("定时任务立即运行已派发：schedule_id={} task_id={} name={}",
                task.getId(), taskId, task.getName());
        return toItem(task);
    }

    @Override
    public int dispatchDue() {
        // 截到秒：next_run_at 是 DATETIME（无小数秒），带纳秒写入会被截断，CAS 永远比不中
        LocalDateTime now = LocalDateTime.now().withNano(0);
        List<ScheduledTask> due = scheduleMapper.selectList(Wrappers.<ScheduledTask>lambdaQuery()
                .eq(ScheduledTask::getEnabled, true)
                .le(ScheduledTask::getNextRunAt, now)
                .orderByAsc(ScheduledTask::getNextRunAt)
                .last("LIMIT " + MAX_DUE_PER_TICK));

        int dispatched = 0;
        for (ScheduledTask task : due) {
            // 先原子认领：多实例同时扫到同一行时，只有一个能更新成功
            if (!claim(task, computeNext(task, now), now)) {
                continue;
            }
            try {
                long taskId = dispatch(task);
                finishRun(task, taskId);
                dispatched += 1;
                log.info("定时任务已派发：schedule_id={} task_id={} name={}",
                        task.getId(), taskId, task.getName());
            } catch (RuntimeException e) {
                // next_run_at 已在认领时推进，这里不再重算：坏任务同样跳过本次，不每分钟重试
                recordFailure(task, e);
                log.warn("定时任务派发失败（已跳过本次）：schedule_id={} name={} reason={}",
                        task.getId(), task.getName(), e.getMessage());
            }
        }
        return dispatched;
    }

    /**
     * 原子认领到期任务：以 {@code next_run_at} 作版本号做 CAS。
     *
     * <p>认领与派发分成两步，是为了让「推进 next_run_at」这件事先落库：
     * 多个实例同时扫到同一行时，只有第一个 UPDATE 命中（影响行数 1），
     * 其余实例拿到 0 直接跳过，不会重复派发。</p>
     *
     * @return 认领成功返回 true；已被其他实例抢走返回 false
     */
    private boolean claim(ScheduledTask task, LocalDateTime nextRunAt, LocalDateTime now) {
        int claimed = scheduleMapper.update(null, Wrappers.<ScheduledTask>lambdaUpdate()
                .eq(ScheduledTask::getId, task.getId())
                .eq(ScheduledTask::getEnabled, true)
                .eq(ScheduledTask::getNextRunAt, task.getNextRunAt())
                .set(ScheduledTask::getNextRunAt, nextRunAt)
                .set(ScheduledTask::getLastRunAt, now)
                .set(ScheduledTask::getUpdatedAt, now));
        if (claimed == 0) {
            log.debug("定时任务已被其他实例认领，跳过：schedule_id={}", task.getId());
            return false;
        }
        task.setNextRunAt(nextRunAt);
        task.setLastRunAt(now);
        task.setUpdatedAt(now);
        return true;
    }

    /**
     * 立即运行的认领：与自动派发同一条 {@code next_run_at} CAS，但不要求 enabled
     * （暂停的定时任务也允许手动运行一次），也不写 {@code last_run_at}
     * （{@code last_run_at} 只在真正派发成功后由 {@link #finishRun} 推进）。
     *
     * @return 认领成功返回 true；已被自动派发/其他实例抢先返回 false
     */
    private boolean claimForRunNow(ScheduledTask task, LocalDateTime nextRunAt, LocalDateTime now) {
        int claimed = scheduleMapper.update(null, Wrappers.<ScheduledTask>lambdaUpdate()
                .eq(ScheduledTask::getId, task.getId())
                .eq(ScheduledTask::getNextRunAt, task.getNextRunAt())
                .set(ScheduledTask::getNextRunAt, nextRunAt)
                .set(ScheduledTask::getUpdatedAt, now));
        if (claimed == 0) {
            log.debug("定时任务立即运行未抢到认领（自动派发在先），跳过：schedule_id={}",
                    task.getId());
            return false;
        }
        task.setNextRunAt(nextRunAt);
        task.setUpdatedAt(now);
        return true;
    }

    /**
     * 派发成功后的记账：运行结果三列（last_status/last_error/last_attempt_at）与
     * last_task_id/run_count 一次写清；不再动 next_run_at（认领时已推进）。
     *
     * <p>用 lambdaUpdate 而不是 updateById：MyBatis-Plus 的 updateById 默认忽略 null，
     * 上次失败写入的 {@code last_error} 在成功时清不掉。</p>
     */
    private void finishRun(ScheduledTask task, long taskId) {
        LocalDateTime now = LocalDateTime.now().withNano(0);
        int runCount = (task.getRunCount() == null ? 0 : task.getRunCount()) + 1;
        scheduleMapper.update(null, Wrappers.<ScheduledTask>lambdaUpdate()
                .eq(ScheduledTask::getId, task.getId())
                .set(ScheduledTask::getLastTaskId, taskId)
                .set(ScheduledTask::getRunCount, runCount)
                .set(ScheduledTask::getLastRunAt, now)
                .set(ScheduledTask::getLastStatus, STATUS_SUCCEEDED)
                .set(ScheduledTask::getLastError, null)
                .set(ScheduledTask::getLastAttemptAt, now)
                .set(ScheduledTask::getUpdatedAt, now));
        task.setLastTaskId(taskId);
        task.setRunCount(runCount);
        task.setLastRunAt(now);
        task.setLastStatus(STATUS_SUCCEEDED);
        task.setLastError(null);
        task.setLastAttemptAt(now);
        task.setUpdatedAt(now);
    }

    /**
     * 派发失败后的记账（WB-4 失败可见）：只写最近一次结果，不改 plan/run_count。
     *
     * <p>next_run_at 在认领时已经推进，所以坏任务不会每分钟重试；失败原因截断到
     * {@link #MAX_ERROR_CHARS} 字符（列宽 500）。失败关联不到新任务，按 W-D3
     * {@code task_events.task_id NOT NULL} 边界<b>不</b>写 task_events，只落本表 + 应用日志。</p>
     */
    private void recordFailure(ScheduledTask task, RuntimeException e) {
        LocalDateTime now = LocalDateTime.now().withNano(0);
        String error = truncateError(e);
        scheduleMapper.update(null, Wrappers.<ScheduledTask>lambdaUpdate()
                .eq(ScheduledTask::getId, task.getId())
                .set(ScheduledTask::getLastStatus, STATUS_FAILED)
                .set(ScheduledTask::getLastError, error)
                .set(ScheduledTask::getLastAttemptAt, now)
                .set(ScheduledTask::getUpdatedAt, now));
        task.setLastStatus(STATUS_FAILED);
        task.setLastError(error);
        task.setLastAttemptAt(now);
        task.setUpdatedAt(now);
    }

    /** 失败摘要：优先异常消息，缺失时退化为异常类名；超 500 字符截断。 */
    static String truncateError(RuntimeException e) {
        String message = e.getMessage();
        if (message == null || message.isBlank()) {
            message = e.getClass().getSimpleName();
        }
        String trimmed = message.trim();
        return trimmed.length() <= MAX_ERROR_CHARS ? trimmed : trimmed.substring(0, MAX_ERROR_CHARS);
    }

    // ---------------------------------------------------------------------
    // 内部
    // ---------------------------------------------------------------------

    private long dispatch(ScheduledTask task) {
        TaskCreateRequest request = new TaskCreateRequest();
        request.setAgentId(task.getAgentId());
        request.setInputText(task.getInputText());
        request.setInputType("text");
        request.setCommandMode(task.getCommandMode());
        request.setWorkspacePath(task.getWorkspacePath());
        request.setTokenBudget(task.getTokenBudget());
        return taskService.createAndDispatch(task.getUserId(), request);
    }

    /**
     * 计算下一次运行时间。
     *
     * <p>daily/weekly 用"从 from 起找下一个未来时刻"，所以暂停很久后恢复也不会立刻补跑。</p>
     */
    private LocalDateTime computeNext(ScheduledTask task, LocalDateTime from) {
        String kind = task.getScheduleKind() == null ? "daily" : task.getScheduleKind();
        return switch (kind) {
            case "interval" -> from.plusMinutes(Math.max(
                    MIN_INTERVAL_MINUTES,
                    task.getIntervalMinutes() == null ? 60 : task.getIntervalMinutes()));
            case "weekly" -> nextWeekly(task, from);
            default -> nextDaily(task, from);
        };
    }

    private LocalDateTime nextDaily(ScheduledTask task, LocalDateTime from) {
        LocalTime time = LocalTime.of(clamp(task.getScheduleHour(), 0, 23),
                clamp(task.getScheduleMinute(), 0, 59));
        LocalDateTime candidate = from.toLocalDate().atTime(time);
        return candidate.isAfter(from) ? candidate : candidate.plusDays(1);
    }

    private LocalDateTime nextWeekly(ScheduledTask task, LocalDateTime from) {
        int target = clamp(task.getScheduleWeekday(), 1, 7);
        LocalTime time = LocalTime.of(clamp(task.getScheduleHour(), 0, 23),
                clamp(task.getScheduleMinute(), 0, 59));
        LocalDate today = from.toLocalDate();
        DayOfWeek current = today.getDayOfWeek();
        int delta = (target - current.getValue() + 7) % 7;
        LocalDateTime candidate = today.plusDays(delta).atTime(time);
        return candidate.isAfter(from) ? candidate : candidate.plusWeeks(1);
    }

    private ScheduledTask findOwned(long id, long userId) {
        ScheduledTask task = scheduleMapper.selectOne(Wrappers.<ScheduledTask>lambdaQuery()
                .eq(ScheduledTask::getId, id)
                .eq(ScheduledTask::getUserId, userId)
                .last("LIMIT 1"));
        if (task == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "定时任务不存在");
        }
        return task;
    }

    private void requireOwnedAgent(long userId, long agentId) {
        Long count = agentMapper.selectCount(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false));
        if (count == null || count == 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "Agent 不存在或不属于当前用户");
        }
    }

    private String normalizeMode(String mode) {
        return "plan".equalsIgnoreCase(mode) ? "plan" : "goal";
    }

    private int clamp(Integer value, int min, int max) {
        if (value == null) {
            return min;
        }
        return Math.max(min, Math.min(max, value));
    }

    private ScheduledTaskItem toItem(ScheduledTask task) {
        return new ScheduledTaskItem(
                task.getId(),
                task.getName(),
                task.getAgentId(),
                task.getInputText(),
                task.getCommandMode(),
                task.getWorkspacePath(),
                task.getTokenBudget(),
                task.getScheduleKind(),
                task.getScheduleHour(),
                task.getScheduleMinute(),
                task.getScheduleWeekday(),
                task.getIntervalMinutes(),
                task.getEnabled(),
                task.getNextRunAt(),
                task.getLastRunAt(),
                task.getLastTaskId(),
                task.getRunCount(),
                task.getCreatedAt(),
                task.getLastStatus(),
                task.getLastError(),
                task.getLastAttemptAt());
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}

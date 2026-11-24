package com.verbot.team.service;

import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.TeamPlanSnapshot;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.TeamPlanRejectedException;
import com.verbot.task.service.TeamPlanService;
import com.verbot.team.dto.request.TeamTemplateCreateRequest;
import com.verbot.team.dto.request.TeamTemplateUpdateRequest;
import com.verbot.team.dto.response.TeamTemplateDeleteData;
import com.verbot.team.dto.response.TeamTemplateDetail;
import com.verbot.team.dto.response.TeamTemplateItem;
import com.verbot.team.dto.response.TeamTemplateUseData;
import com.verbot.team.entity.TeamTemplate;
import com.verbot.team.mapper.TeamTemplateMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import tools.jackson.databind.ObjectMapper;

/**
 * 团队模板服务（WB-19 Stage C3，additive）。
 *
 * <p>职责（owner-only，所有查询/写入都带 {@code user_id}）：</p>
 * <ul>
 *   <li>{@link #create}：从<b>已确认</b>团队任务保存模板。请求只含 task_id/name/description；
 *       plan 由服务端读取父任务 {@code work_reports(status='team_plan')} 最新快照，
 *       经 {@link TeamPlanService#validatePlanShape} 复核后写入 {@code plan_json}，
 *       <b>不信任客户端 plan</b>；任务不存在/越权 404，未确认 400（team_plan_missing）。</li>
 *   <li>{@link #list} / {@link #get}：分页列表与详情（详情含 plan 供预览）。</li>
 *   <li>{@link #update}：改 name/description/plan（plan 仍按 {@code team_plan_v1} 形态校验）。</li>
 *   <li>{@link #delete}：软删（is_deleted=1），不物理删除。</li>
 *   <li>{@link #use}：原子 {@code use_count+1} + {@code last_used_at}，仅统计。</li>
 * </ul>
 *
 * <p>边界：不新增 WS/事件/任务状态；不自动执行；使用模板建团队仍走既有
 * {@code POST /api/v1/tasks/{task_id}/team-plan/confirm}。模板端点不受
 * {@code verbot.team.enabled} 开关影响（历史模板在功能关闭后仍可查看/清理）。</p>
 */
@Service
public class TeamTemplateService {

    private static final Logger log = LoggerFactory.getLogger(TeamTemplateService.class);

    /** 团队快照在 {@code work_reports.status} 的标记值（与 TeamPlanTxService 同口径）。 */
    static final String SNAPSHOT_STATUS = "team_plan";

    static final int MAX_NAME_CHARS = 100;

    static final int MAX_DESCRIPTION_CHARS = 500;

    static final int DEFAULT_PAGE_SIZE = 20;

    static final int MAX_PAGE_SIZE = 100;

    private final TeamTemplateMapper teamTemplateMapper;

    private final TaskMapper taskMapper;

    private final TeamPlanService teamPlanService;

    private final JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper;

    public TeamTemplateService(TeamTemplateMapper teamTemplateMapper,
                               TaskMapper taskMapper,
                               TeamPlanService teamPlanService,
                               JdbcTemplate jdbcTemplate,
                               ObjectMapper objectMapper) {
        this.teamTemplateMapper = teamTemplateMapper;
        this.taskMapper = taskMapper;
        this.teamPlanService = teamPlanService;
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
    }

    // ---------------------------------------------------------------------
    // 写：保存 / 更新 / 软删 / 使用计数（登录态入口）
    // ---------------------------------------------------------------------

    /** 从已确认团队任务保存为个人模板（登录态入口）。 */
    public TeamTemplateDetail create(TeamTemplateCreateRequest request) {
        return create(requireLoginUserId(), request);
    }

    public TeamTemplateDetail update(long templateId, TeamTemplateUpdateRequest request) {
        return update(requireLoginUserId(), templateId, request);
    }

    public TeamTemplateDeleteData delete(long templateId) {
        return delete(requireLoginUserId(), templateId);
    }

    public TeamTemplateUseData use(long templateId) {
        return use(requireLoginUserId(), templateId);
    }

    // ---------------------------------------------------------------------
    // 读：列表 / 详情（登录态入口）
    // ---------------------------------------------------------------------

    public PageResult<TeamTemplateItem> list(int page, int size) {
        return list(requireLoginUserId(), page, size);
    }

    public TeamTemplateDetail get(long templateId) {
        return get(requireLoginUserId(), templateId);
    }

    // ---------------------------------------------------------------------
    // 实现
    // ---------------------------------------------------------------------

    TeamTemplateDetail create(long userId, TeamTemplateCreateRequest request) {
        if (request == null || request.getTaskId() == null) {
            throw invalid("task_id 不能为空");
        }
        String name = normalizeName(request.getName());
        String description = normalizeDescription(request.getDescription());

        Task task = findOwnedTask(userId, request.getTaskId());
        TeamPlanSnapshot snapshot = readLatestSnapshot(task.getId());
        if (snapshot == null || snapshot.getTeamPlan() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "team_plan_missing：该任务尚未确认团队方案，不能保存为模板");
        }
        TeamPlanV1 plan = validatePlan(snapshot.getTeamPlan());

        LocalDateTime now = LocalDateTime.now();
        TeamTemplate entity = new TeamTemplate();
        entity.setUserId(userId);
        entity.setName(name);
        entity.setDescription(description);
        entity.setBrief(plan.getBrief());
        entity.setPlanJson(serializePlan(plan));
        entity.setSourceTaskId(task.getId());
        entity.setUseCount(0);
        entity.setIsDeleted(false);
        entity.setCreatedAt(now);
        entity.setUpdatedAt(now);
        teamTemplateMapper.insert(entity);
        log.info("团队模板已保存：template_id={} user_id={} source_task_id={} members={}",
                entity.getId(), userId, task.getId(),
                plan.getMembers() == null ? 0 : plan.getMembers().size());
        return toDetail(entity, plan);
    }

    TeamTemplateDetail update(long userId, long templateId, TeamTemplateUpdateRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        boolean hasName = request.getName() != null;
        boolean hasDescription = request.getDescription() != null;
        boolean hasPlan = request.getPlan() != null;
        if (!hasName && !hasDescription && !hasPlan) {
            throw invalid("name/description/plan 至少提供一个");
        }
        String name = hasName ? normalizeName(request.getName()) : null;
        String description = hasDescription ? normalizeDescription(request.getDescription()) : null;
        TeamPlanV1 plan = hasPlan ? validatePlan(request.getPlan()) : null;

        LambdaUpdateWrapper<TeamTemplate> update = Wrappers.lambdaUpdate();
        update.eq(TeamTemplate::getId, templateId)
                .eq(TeamTemplate::getUserId, userId)
                .eq(TeamTemplate::getIsDeleted, false);
        if (hasName) {
            update.set(TeamTemplate::getName, name);
        }
        if (hasDescription) {
            update.set(TeamTemplate::getDescription, description);
        }
        if (hasPlan) {
            update.set(TeamTemplate::getPlanJson, serializePlan(plan));
            update.set(TeamTemplate::getBrief, plan.getBrief());
        }
        update.set(TeamTemplate::getUpdatedAt, LocalDateTime.now());
        int rows = teamTemplateMapper.update(null, update);
        if (rows == 0) {
            throw notFound();
        }
        log.info("团队模板已更新：template_id={} user_id={} name={} description={} plan={}",
                templateId, userId, hasName, hasDescription, hasPlan);
        return get(userId, templateId);
    }

    TeamTemplateDeleteData delete(long userId, long templateId) {
        LambdaUpdateWrapper<TeamTemplate> update = Wrappers.lambdaUpdate();
        update.eq(TeamTemplate::getId, templateId)
                .eq(TeamTemplate::getUserId, userId)
                .eq(TeamTemplate::getIsDeleted, false)
                .set(TeamTemplate::getIsDeleted, true)
                .set(TeamTemplate::getUpdatedAt, LocalDateTime.now());
        int rows = teamTemplateMapper.update(null, update);
        if (rows == 0) {
            throw notFound();
        }
        log.info("团队模板已软删：template_id={} user_id={}", templateId, userId);
        return new TeamTemplateDeleteData(templateId, true);
    }

    TeamTemplateUseData use(long userId, long templateId) {
        LocalDateTime now = LocalDateTime.now();
        LambdaUpdateWrapper<TeamTemplate> update = Wrappers.lambdaUpdate();
        update.eq(TeamTemplate::getId, templateId)
                .eq(TeamTemplate::getUserId, userId)
                .eq(TeamTemplate::getIsDeleted, false)
                .setSql("use_count = use_count + 1")
                .set(TeamTemplate::getLastUsedAt, now)
                .set(TeamTemplate::getUpdatedAt, now);
        int rows = teamTemplateMapper.update(null, update);
        if (rows == 0) {
            throw notFound();
        }
        TeamTemplate entity = findOwnedTemplate(userId, templateId);
        if (entity == null) {
            throw notFound();
        }
        log.info("团队模板已使用：template_id={} user_id={} use_count={}",
                templateId, userId, entity.getUseCount());
        return new TeamTemplateUseData(entity.getId(), entity.getUseCount(), entity.getLastUsedAt());
    }

    PageResult<TeamTemplateItem> list(long userId, int page, int size) {
        int p = Math.max(1, page);
        int s = size <= 0 ? DEFAULT_PAGE_SIZE : Math.min(size, MAX_PAGE_SIZE);
        var wrapper = Wrappers.<TeamTemplate>lambdaQuery()
                .eq(TeamTemplate::getUserId, userId)
                .eq(TeamTemplate::getIsDeleted, false);
        long total = teamTemplateMapper.selectCount(wrapper);
        wrapper.orderByDesc(TeamTemplate::getUpdatedAt)
                .orderByDesc(TeamTemplate::getId)
                .last("LIMIT " + s + " OFFSET " + (long) (p - 1) * s);
        List<TeamTemplateItem> records = teamTemplateMapper.selectList(wrapper).stream()
                .map(this::toItem)
                .toList();
        return PageResult.of(records, total, p, s);
    }

    TeamTemplateDetail get(long userId, long templateId) {
        TeamTemplate entity = findOwnedTemplate(userId, templateId);
        if (entity == null) {
            throw notFound();
        }
        return toDetail(entity, parsePlan(entity));
    }

    // ---------------------------------------------------------------------
    // 快照读取 / 校验 / 序列化
    // ---------------------------------------------------------------------

    /**
     * 读取父任务 {@code work_reports(status='team_plan')} 最新快照；无快照/解析失败返回 null。
     * 与 {@code TeamPlanService.readLatestSnapshot} 同 SQL，但本服务只读、不参与幂等判定。
     */
    TeamPlanSnapshot readLatestSnapshot(long parentTaskId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT conclusions FROM work_reports WHERE task_id = ? AND status = ?"
                        + " ORDER BY id DESC LIMIT 1",
                parentTaskId, SNAPSHOT_STATUS);
        if (rows.isEmpty()) {
            return null;
        }
        Object raw = rows.get(0).get("conclusions");
        if (raw == null || !StringUtils.hasText(String.valueOf(raw))) {
            return null;
        }
        try {
            return objectMapper.readValue(String.valueOf(raw), TeamPlanSnapshot.class);
        } catch (RuntimeException ex) {
            log.warn("团队方案快照解析失败：parent_id={}（模板保存拒绝，不伪造计划）", parentTaskId);
            return null;
        }
    }

    private TeamPlanV1 validatePlan(TeamPlanV1 raw) {
        try {
            return teamPlanService.validatePlanShape(raw);
        } catch (TeamPlanRejectedException ex) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    ex.getReasonCode() + "：" + ex.getMessage());
        }
    }

    private String serializePlan(TeamPlanV1 plan) {
        try {
            return objectMapper.writeValueAsString(plan);
        } catch (RuntimeException ex) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "团队计划序列化失败");
        }
    }

    private TeamPlanV1 parsePlan(TeamTemplate entity) {
        try {
            return objectMapper.readValue(entity.getPlanJson(), TeamPlanV1.class);
        } catch (RuntimeException ex) {
            log.warn("团队模板 plan 解析失败：template_id={}", entity.getId());
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "团队模板计划数据损坏");
        }
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    private Task findOwnedTask(long userId, long taskId) {
        Task task = taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .last("LIMIT 1"));
        if (task == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务不存在或不属于当前用户");
        }
        return task;
    }

    private TeamTemplate findOwnedTemplate(long userId, long templateId) {
        return teamTemplateMapper.selectOne(Wrappers.<TeamTemplate>lambdaQuery()
                .eq(TeamTemplate::getId, templateId)
                .eq(TeamTemplate::getUserId, userId)
                .eq(TeamTemplate::getIsDeleted, false)
                .last("LIMIT 1"));
    }

    private static String normalizeName(String raw) {
        String name = raw == null ? "" : raw.strip();
        if (name.isEmpty() || name.length() > MAX_NAME_CHARS) {
            throw invalid("模板名称不能为空且不超过 " + MAX_NAME_CHARS + " 字");
        }
        return name;
    }

    private static String normalizeDescription(String raw) {
        if (raw == null) {
            return null;
        }
        String description = raw.strip();
        if (description.length() > MAX_DESCRIPTION_CHARS) {
            throw invalid("模板描述不能超过 " + MAX_DESCRIPTION_CHARS + " 字");
        }
        return description.isEmpty() ? null : description;
    }

    private static BusinessException invalid(String message) {
        return new BusinessException(ResultCode.PARAM_INVALID, "invalid_request：" + message);
    }

    private static BusinessException notFound() {
        return new BusinessException(ResultCode.NOT_FOUND, "模板不存在或不属于当前用户");
    }

    private TeamTemplateItem toItem(TeamTemplate entity) {
        return new TeamTemplateItem(entity.getId(), entity.getName(), entity.getDescription(),
                entity.getBrief(), entity.getSourceTaskId(),
                entity.getUseCount() == null ? 0 : entity.getUseCount(),
                entity.getLastUsedAt(), entity.getCreatedAt(), entity.getUpdatedAt());
    }

    private TeamTemplateDetail toDetail(TeamTemplate entity, TeamPlanV1 plan) {
        return new TeamTemplateDetail(entity.getId(), entity.getName(), entity.getDescription(),
                entity.getBrief(), entity.getSourceTaskId(),
                entity.getUseCount() == null ? 0 : entity.getUseCount(),
                entity.getLastUsedAt(), entity.getCreatedAt(), entity.getUpdatedAt(), plan);
    }
}
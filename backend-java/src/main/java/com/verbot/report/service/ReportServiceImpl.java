package com.verbot.report.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.entity.WorkReport;
import com.verbot.callback.mapper.WorkReportMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.report.dto.response.WorkReportItem;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import tools.jackson.databind.ObjectMapper;

import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.util.List;

/**
 * 结构化工作报告只读查询实现（M1-F）。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>隔离：{@code work_reports} 无 {@code user_id}，以「当前用户的 Agent 集合」为边界；</li>
 *   <li>分页：与既有服务一致，count + 手工 LIMIT/OFFSET（无分页拦截器）；参数归一化，不拼接外部输入；</li>
 *   <li>JSON 列（交付物/结论/证据/未决问题）解析为对象返回，保留证据来源。</li>
 * </ul>
 */
@Service
public class ReportServiceImpl implements ReportService {

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 100;

    private final WorkReportMapper workReportMapper;

    private final AgentMapper agentMapper;

    private final ObjectMapper objectMapper;

    public ReportServiceImpl(WorkReportMapper workReportMapper,
                             AgentMapper agentMapper,
                             ObjectMapper objectMapper) {
        this.workReportMapper = workReportMapper;
        this.agentMapper = agentMapper;
        this.objectMapper = objectMapper;
    }

    @Override
    public PageResult<WorkReportItem> list(Long workspaceId, Long taskId, Long agentId,
                                           String status, int page, int size) {
        return list(requireLoginUserId(), workspaceId, taskId, agentId, status, page, size);
    }

    PageResult<WorkReportItem> list(long userId, Long workspaceId, Long taskId, Long agentId,
                                    String status, int page, int size) {
        int p = normalizePage(page);
        int s = normalizeSize(size);
        List<Long> ownedAgentIds = ownedAgentIds(userId);
        if (ownedAgentIds.isEmpty()) {
            return PageResult.empty(p, s);
        }
        LambdaQueryWrapper<WorkReport> wrapper = Wrappers.<WorkReport>lambdaQuery()
                .in(WorkReport::getAgentId, ownedAgentIds);
        if (workspaceId != null) {
            wrapper.eq(WorkReport::getWorkspaceId, workspaceId);
        }
        if (taskId != null) {
            wrapper.eq(WorkReport::getTaskId, taskId);
        }
        if (agentId != null) {
            wrapper.eq(WorkReport::getAgentId, agentId);
        }
        if (StringUtils.hasText(status)) {
            wrapper.eq(WorkReport::getStatus, status);
        }
        long total = workReportMapper.selectCount(wrapper);
        wrapper.orderByDesc(WorkReport::getCreatedAt);
        List<WorkReportItem> records = workReportMapper.selectList(wrapper.last(buildLimitSql(p, s)))
                .stream().map(this::toItem).toList();
        return PageResult.of(records, total, p, s);
    }

    /** 当前用户未软删的 Agent id 集合（隔离边界）。 */
    private List<Long> ownedAgentIds(long userId) {
        return agentMapper.selectList(Wrappers.<Agent>lambdaQuery()
                        .eq(Agent::getUserId, userId)
                        .eq(Agent::getIsDeleted, false)
                        .select(Agent::getId))
                .stream().map(Agent::getId).toList();
    }

    private WorkReportItem toItem(WorkReport report) {
        WorkReportItem item = new WorkReportItem();
        item.setId(report.getId());
        item.setWorkspaceId(report.getWorkspaceId());
        item.setAgentId(report.getAgentId());
        item.setTaskId(report.getTaskId());
        item.setStatus(report.getStatus());
        item.setSummary(report.getSummary());
        item.setDeliverables(parseJson(report.getDeliverables()));
        item.setConclusions(parseJson(report.getConclusions()));
        item.setEvidence(parseJson(report.getEvidence()));
        item.setOpenIssues(parseJson(report.getOpenIssues()));
        item.setBlockers(report.getBlockers());
        item.setFollowUps(report.getFollowUps());
        item.setInfoUpdatedAt(report.getInfoUpdatedAt());
        item.setCreatedAt(report.getCreatedAt());
        item.setUpdatedAt(report.getUpdatedAt());
        return item;
    }

    /** 落库 JSON 文本 → 对象（空值/解析失败返回 null，不伪造）。 */
    private Object parseJson(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            return objectMapper.readValue(json, Object.class);
        } catch (RuntimeException e) {
            return null;
        }
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    private int normalizePage(int page) {
        return page < 1 ? 1 : page;
    }

    private int normalizeSize(int size) {
        if (size < 1) {
            return DEFAULT_PAGE_SIZE;
        }
        return Math.min(size, MAX_PAGE_SIZE);
    }

    private String buildLimitSql(int page, int size) {
        long offset = (long) (page - 1) * size;
        return "LIMIT " + size + " OFFSET " + offset;
    }
}
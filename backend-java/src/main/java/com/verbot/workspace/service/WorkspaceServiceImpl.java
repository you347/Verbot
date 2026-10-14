package com.verbot.workspace.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.workspace.dto.request.WorkspaceCreateRequest;
import com.verbot.workspace.dto.response.WorkspaceItem;
import com.verbot.workspace.entity.Workspace;
import com.verbot.workspace.mapper.WorkspaceMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/**
 * 工作区服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：所有查询/写入强制带 {@code user_id}（越权即 404）；</li>
 *   <li>软删除：查询仅取 {@code is_deleted=0}；</li>
 *   <li>默认工作区：创建 Agent 时若用户尚无工作区，自动建「default」并绑定；</li>
 *   <li>错误码仅复用冻结的 {@link ResultCode}，未新增码值。</li>
 * </ul>
 */
@Service
public class WorkspaceServiceImpl implements WorkspaceService {

    private static final Logger log = LoggerFactory.getLogger(WorkspaceServiceImpl.class);

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 100;

    /** 用户默认工作区名称（创建 Agent 时缺省绑定）。 */
    private static final String DEFAULT_WORKSPACE_NAME = "default";

    private static final String DEFAULT_WORKSPACE_DESCRIPTION = "用户默认工作区（系统自动创建）";

    private final WorkspaceMapper workspaceMapper;

    public WorkspaceServiceImpl(WorkspaceMapper workspaceMapper) {
        this.workspaceMapper = workspaceMapper;
    }

    @Override
    public PageResult<WorkspaceItem> list(int page, int size) {
        return list(requireLoginUserId(), page, size);
    }

    @Override
    public WorkspaceItem create(WorkspaceCreateRequest request) {
        return create(requireLoginUserId(), request);
    }

    // ---------------------------------------------------------------------
    // 内部实现（显式 userId，便于单元测试；生产由上方方法注入登录态 userId）
    // ---------------------------------------------------------------------

    PageResult<WorkspaceItem> list(long userId, int page, int size) {
        int p = normalizePage(page);
        int s = normalizeSize(size);
        LambdaQueryWrapper<Workspace> wrapper = Wrappers.<Workspace>lambdaQuery()
                .eq(Workspace::getUserId, userId)
                .eq(Workspace::getIsDeleted, false);
        long total = workspaceMapper.selectCount(wrapper);
        wrapper.orderByAsc(Workspace::getCreatedAt).orderByAsc(Workspace::getId);
        List<WorkspaceItem> records = workspaceMapper.selectList(wrapper.last(buildLimitSql(p, s)))
                .stream().map(this::toItem).toList();
        return PageResult.of(records, total, p, s);
    }

    @Transactional
    WorkspaceItem create(long userId, WorkspaceCreateRequest request) {
        ensureNameAvailable(userId, request.getName());
        Workspace workspace = new Workspace();
        workspace.setUserId(userId);
        workspace.setName(request.getName());
        workspace.setDescription(request.getDescription());
        workspace.setIsDeleted(false);
        workspaceMapper.insert(workspace);
        return toItem(workspace);
    }

    @Override
    @Transactional
    public Long getOrCreateDefaultWorkspaceId(long userId) {
        Workspace existing = findActiveByName(userId, DEFAULT_WORKSPACE_NAME);
        if (existing != null) {
            return existing.getId();
        }
        Workspace workspace = new Workspace();
        workspace.setUserId(userId);
        workspace.setName(DEFAULT_WORKSPACE_NAME);
        workspace.setDescription(DEFAULT_WORKSPACE_DESCRIPTION);
        workspace.setIsDeleted(false);
        try {
            workspaceMapper.insert(workspace);
            return workspace.getId();
        } catch (DuplicateKeyException e) {
            // 并发下已有其他请求创建了默认工作区，回读即可（不视为错误）。
            Workspace created = findActiveByName(userId, DEFAULT_WORKSPACE_NAME);
            if (created == null) {
                throw e;
            }
            log.debug("默认工作区并发创建，回读已存在的工作区：user_id={}, workspace_id={}",
                    userId, created.getId());
            return created.getId();
        }
    }

    @Override
    public Long requireOwnedWorkspaceId(long userId, Long workspaceId) {
        if (workspaceId == null) {
            return null;
        }
        Workspace workspace = workspaceMapper.selectOne(Wrappers.<Workspace>lambdaQuery()
                .eq(Workspace::getId, workspaceId)
                .eq(Workspace::getUserId, userId)
                .eq(Workspace::getIsDeleted, false)
                .last("LIMIT 1"));
        if (workspace == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "工作区不存在或不属于当前用户");
        }
        return workspace.getId();
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private Workspace findActiveByName(long userId, String name) {
        return workspaceMapper.selectOne(Wrappers.<Workspace>lambdaQuery()
                .eq(Workspace::getUserId, userId)
                .eq(Workspace::getName, name)
                .eq(Workspace::getIsDeleted, false)
                .last("LIMIT 1"));
    }

    private void ensureNameAvailable(long userId, String name) {
        if (findActiveByName(userId, name) != null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "工作区名称已存在");
        }
    }

    private WorkspaceItem toItem(Workspace workspace) {
        WorkspaceItem item = new WorkspaceItem();
        item.setId(workspace.getId());
        item.setUserId(workspace.getUserId());
        item.setName(workspace.getName());
        item.setDescription(workspace.getDescription());
        item.setIsDeleted(workspace.getIsDeleted());
        item.setCreatedAt(workspace.getCreatedAt());
        item.setUpdatedAt(workspace.getUpdatedAt());
        return item;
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

    /** 手工分页 SQL（分页参数已归一化，不拼接外部输入）。 */
    private String buildLimitSql(int page, int size) {
        long offset = (long) (page - 1) * size;
        return "LIMIT " + size + " OFFSET " + offset;
    }
}
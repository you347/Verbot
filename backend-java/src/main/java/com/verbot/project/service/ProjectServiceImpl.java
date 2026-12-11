package com.verbot.project.service;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.project.dto.request.ProjectCreateRequest;
import com.verbot.project.dto.request.ProjectUpdateRequest;
import com.verbot.project.dto.response.ProjectItem;
import com.verbot.project.entity.Project;
import com.verbot.project.mapper.ProjectMapper;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.workspace.service.WorkspacePathResolver;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 项目服务实现（2026-12-11）。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：一切查询/写入强制带 {@code user_id}；越权一律 404；</li>
 *   <li>工作区校验复用 {@link WorkspacePathResolver}（宿主→容器映射 + Guard 白名单）；</li>
 *   <li>同用户同工作区只允许一个项目（软删后可重建）；</li>
 *   <li>「未归档」系统项目每用户惰性创建，承接无项目会话，不可删除/修改。</li>
 * </ul>
 */
@Service
public class ProjectServiceImpl implements ProjectService {

    private static final int NAME_MAX_LENGTH = 100;

    private static final String INBOX_NAME = "未归档";

    private final ProjectMapper projectMapper;

    private final SessionMapper sessionMapper;

    private final WorkspacePathResolver workspacePathResolver;

    public ProjectServiceImpl(ProjectMapper projectMapper,
                              SessionMapper sessionMapper,
                              WorkspacePathResolver workspacePathResolver) {
        this.projectMapper = projectMapper;
        this.sessionMapper = sessionMapper;
        this.workspacePathResolver = workspacePathResolver;
    }

    @Override
    public List<ProjectItem> list(boolean includeArchived) {
        return list(requireLoginUserId(), includeArchived);
    }

    List<ProjectItem> list(long userId, boolean includeArchived) {
        getOrCreateInbox(userId);

        var wrapper = Wrappers.<Project>lambdaQuery()
                .eq(Project::getUserId, userId)
                .isNull(Project::getDeletedAt);
        if (!includeArchived) {
            wrapper.eq(Project::getArchived, 0);
        }
        wrapper.orderByDesc(Project::getPinned)
                .orderByAsc(Project::getSortOrder)
                .orderByDesc(Project::getUpdatedAt)
                .orderByAsc(Project::getId);
        List<Project> projects = projectMapper.selectList(wrapper);

        // 会话统计一次取全量（个人应用量级），避免逐项目 count 的 N+1。
        List<Session> sessions = sessionMapper.selectList(Wrappers.<Session>lambdaQuery()
                .eq(Session::getUserId, userId)
                .eq(Session::getIsDeleted, 0));
        Map<Long, Integer> counts = new HashMap<>();
        Map<Long, LocalDateTime> lastAt = new HashMap<>();
        for (Session session : sessions) {
            Long projectId = session.getProjectId();
            if (projectId == null) {
                continue;
            }
            counts.merge(projectId, 1, Integer::sum);
            LocalDateTime at = session.getLastMessageAt();
            if (at != null && (lastAt.get(projectId) == null || at.isAfter(lastAt.get(projectId)))) {
                lastAt.put(projectId, at);
            }
        }
        List<ProjectItem> items = new ArrayList<>();
        for (Project project : projects) {
            items.add(toItem(project, counts.getOrDefault(project.getId(), 0), lastAt.get(project.getId())));
        }
        return items;
    }

    @Override
    @Transactional
    public ProjectItem create(ProjectCreateRequest request) {
        long userId = requireLoginUserId();
        String name = normalizeName(request.getName());
        String workspace = workspacePathResolver.resolve(request.getWorkspacePath().trim()).normalizedPath();

        long duplicated = projectMapper.selectCount(Wrappers.<Project>lambdaQuery()
                .eq(Project::getUserId, userId)
                .eq(Project::getWorkspacePath, workspace)
                .isNull(Project::getDeletedAt));
        if (duplicated > 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "该文件夹已经是一个项目");
        }

        LocalDateTime now = LocalDateTime.now();
        Project project = new Project();
        project.setUserId(userId);
        project.setName(name);
        project.setWorkspacePath(workspace);
        project.setPinned(0);
        project.setArchived(0);
        project.setSortOrder(0);
        project.setIsInbox(0);
        project.setCreatedAt(now);
        project.setUpdatedAt(now);
        projectMapper.insert(project);
        return toItem(project, 0, null);
    }

    @Override
    @Transactional
    public ProjectItem update(long projectId, ProjectUpdateRequest request) {
        long userId = requireLoginUserId();
        Project project = requireOwned(userId, projectId);
        if (isTrue(project.getIsInbox())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "未归档项目不可修改");
        }
        boolean hasName = request != null && request.getName() != null;
        boolean hasPinned = request != null && request.getPinned() != null;
        boolean hasArchived = request != null && request.getArchived() != null;
        if (!hasName && !hasPinned && !hasArchived) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "至少需要提供 name / pinned / archived 中的一个字段");
        }

        var update = Wrappers.<Project>lambdaUpdate()
                .eq(Project::getId, projectId)
                .eq(Project::getUserId, userId)
                .isNull(Project::getDeletedAt);
        if (hasName) {
            update.set(Project::getName, normalizeName(request.getName()));
        }
        if (hasPinned) {
            update.set(Project::getPinned, Boolean.TRUE.equals(request.getPinned()) ? 1 : 0);
        }
        if (hasArchived) {
            update.set(Project::getArchived, Boolean.TRUE.equals(request.getArchived()) ? 1 : 0);
        }
        update.set(Project::getUpdatedAt, LocalDateTime.now());
        projectMapper.update(null, update);

        Project updated = requireOwned(userId, projectId);
        return toItem(updated, countSessions(userId, projectId), null);
    }

    @Override
    @Transactional
    public void delete(long projectId) {
        long userId = requireLoginUserId();
        Project project = requireOwned(userId, projectId);
        if (isTrue(project.getIsInbox())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "未归档项目不可删除");
        }
        Project inbox = getOrCreateInbox(userId);
        sessionMapper.update(null, Wrappers.<Session>lambdaUpdate()
                .eq(Session::getUserId, userId)
                .eq(Session::getProjectId, projectId)
                .set(Session::getProjectId, inbox.getId())
                .set(Session::getUpdatedAt, LocalDateTime.now()));
        projectMapper.update(null, Wrappers.<Project>lambdaUpdate()
                .eq(Project::getId, projectId)
                .eq(Project::getUserId, userId)
                .set(Project::getDeletedAt, LocalDateTime.now())
                .set(Project::getUpdatedAt, LocalDateTime.now()));
    }

    @Override
    public Project requireTaskProject(long userId, long projectId) {
        Project project = requireOwned(userId, projectId);
        if (isTrue(project.getIsInbox())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "未归档项目不能新建任务，请先选择或创建项目");
        }
        if (isTrue(project.getArchived())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "项目已归档，请先恢复后再新建任务");
        }
        if (!StringUtils.hasText(project.getWorkspacePath())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "项目缺少工作区路径");
        }
        return project;
    }

    @Override
    public Project findByWorkspace(long userId, String workspacePath) {
        if (!StringUtils.hasText(workspacePath)) {
            return null;
        }
        return projectMapper.selectOne(Wrappers.<Project>lambdaQuery()
                .eq(Project::getUserId, userId)
                .eq(Project::getWorkspacePath, workspacePath)
                .isNull(Project::getDeletedAt)
                .last("LIMIT 1"));
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private Project requireOwned(long userId, long projectId) {
        Project project = projectMapper.selectOne(Wrappers.<Project>lambdaQuery()
                .eq(Project::getId, projectId)
                .eq(Project::getUserId, userId)
                .isNull(Project::getDeletedAt)
                .last("LIMIT 1"));
        if (project == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "项目不存在");
        }
        return project;
    }

    /** 惰性创建「未归档」系统项目（每用户一个）。 */
    Project getOrCreateInbox(long userId) {
        Project inbox = projectMapper.selectOne(Wrappers.<Project>lambdaQuery()
                .eq(Project::getUserId, userId)
                .eq(Project::getIsInbox, 1)
                .isNull(Project::getDeletedAt)
                .last("LIMIT 1"));
        if (inbox != null) {
            return inbox;
        }
        LocalDateTime now = LocalDateTime.now();
        inbox = new Project();
        inbox.setUserId(userId);
        inbox.setName(INBOX_NAME);
        inbox.setWorkspacePath("");
        inbox.setPinned(0);
        inbox.setArchived(0);
        inbox.setSortOrder(999_999);
        inbox.setIsInbox(1);
        inbox.setCreatedAt(now);
        inbox.setUpdatedAt(now);
        projectMapper.insert(inbox);
        return inbox;
    }

    private int countSessions(long userId, long projectId) {
        Long count = sessionMapper.selectCount(Wrappers.<Session>lambdaQuery()
                .eq(Session::getUserId, userId)
                .eq(Session::getProjectId, projectId)
                .eq(Session::getIsDeleted, 0));
        return count == null ? 0 : count.intValue();
    }

    private ProjectItem toItem(Project project, int sessionCount, LocalDateTime lastMessageAt) {
        ProjectItem item = new ProjectItem();
        item.setId(project.getId());
        item.setName(project.getName());
        item.setWorkspacePath(project.getWorkspacePath());
        item.setPinned(isTrue(project.getPinned()));
        item.setArchived(isTrue(project.getArchived()));
        item.setIsInbox(isTrue(project.getIsInbox()));
        item.setSessionCount(sessionCount);
        item.setLastMessageAt(lastMessageAt);
        item.setCreatedAt(project.getCreatedAt());
        item.setUpdatedAt(project.getUpdatedAt());
        return item;
    }

    private String normalizeName(String raw) {
        String name = raw == null ? "" : raw.trim();
        if (name.isEmpty() || name.length() > NAME_MAX_LENGTH) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "项目名称需为 1~" + NAME_MAX_LENGTH + " 个字符");
        }
        return name;
    }

    private boolean isTrue(Integer value) {
        return value != null && value == 1;
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}

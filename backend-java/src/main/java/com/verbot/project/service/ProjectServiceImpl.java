package com.verbot.project.service;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.project.dto.ProjectFolder;
import com.verbot.project.dto.request.ProjectCreateRequest;
import com.verbot.project.dto.request.ProjectUpdateRequest;
import com.verbot.project.dto.response.ProjectItem;
import com.verbot.project.entity.Project;
import com.verbot.project.mapper.ProjectMapper;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.workspace.service.WorkspacePathResolver;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * 项目服务实现（2026-12-11；LA-13 扩展多文件夹）。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：一切查询/写入强制带 {@code user_id}；越权一律 404；</li>
 *   <li>工作区校验复用 {@link WorkspacePathResolver}（宿主→容器映射 + Guard 白名单）；</li>
 *   <li>同用户同主工作区只允许一个项目（软删后可重建）；</li>
 *   <li>「未归档」系统项目每用户惰性创建，承接无项目会话，不可删除/修改；</li>
 *   <li>LA-13：项目可关联多个文件夹（全部可写，主文件夹恰好 1 个并镜像到 workspace_path）；
 *       文件夹集合变化时须提供 apply_to（new_sessions_only / active_sessions），并写审计日志。</li>
 * </ul>
 */
@Service
public class ProjectServiceImpl implements ProjectService {

    private static final Logger log = LoggerFactory.getLogger(ProjectServiceImpl.class);

    private static final int NAME_MAX_LENGTH = 100;

    private static final String INBOX_NAME = "未归档";

    private static final Set<String> ACTIVE_TASK_STATUSES =
            Set.of("planning", "executing", "waiting_input", "retrying");

    private final ProjectMapper projectMapper;

    private final SessionMapper sessionMapper;

    private final WorkspacePathResolver workspacePathResolver;

    private final TaskMapper taskMapper;

    private final JdbcTemplate jdbcTemplate;

    @Autowired(required = false)
    private ObjectMapper objectMapper = new ObjectMapper();

    /** 文件夹数上限（§18.7 默认 8，配置项可调）。 */
    @Value("${verbot.workspace.max-folders:8}")
    private int maxFolders = 8;

    @Autowired
    public ProjectServiceImpl(ProjectMapper projectMapper,
                              SessionMapper sessionMapper,
                              WorkspacePathResolver workspacePathResolver,
                              TaskMapper taskMapper,
                              JdbcTemplate jdbcTemplate) {
        this.projectMapper = projectMapper;
        this.sessionMapper = sessionMapper;
        this.workspacePathResolver = workspacePathResolver;
        this.taskMapper = taskMapper;
        this.jdbcTemplate = jdbcTemplate;
    }

    /** 兼容旧构造（纯单测/旧调用）：无任务查询/审计能力。 */
    public ProjectServiceImpl(ProjectMapper projectMapper,
                              SessionMapper sessionMapper,
                              WorkspacePathResolver workspacePathResolver) {
        this(projectMapper, sessionMapper, workspacePathResolver, null, null);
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
        List<ProjectFolder> folders = normalizeFolders(request.getFolders(), request.getWorkspacePath());
        String primaryPath = primaryPathOf(folders);

        long duplicated = projectMapper.selectCount(Wrappers.<Project>lambdaQuery()
                .eq(Project::getUserId, userId)
                .eq(Project::getWorkspacePath, primaryPath)
                .isNull(Project::getDeletedAt));
        if (duplicated > 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "该文件夹已经是一个项目");
        }

        LocalDateTime now = LocalDateTime.now();
        Project project = new Project();
        project.setUserId(userId);
        project.setName(name);
        project.setWorkspacePath(primaryPath);
        project.setFolders(writeFolders(folders));
        project.setFoldersVersion(0);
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
        boolean hasFolders = request != null && request.getFolders() != null;
        if (!hasName && !hasPinned && !hasArchived && !hasFolders) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "至少需要提供 name / pinned / archived / folders 中的一个字段");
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

        boolean foldersChanged = false;
        List<ProjectFolder> newFolders = null;
        int beforeVersion = project.getFoldersVersion() == null ? 0 : project.getFoldersVersion();
        if (hasFolders) {
            if (request.getFolders().isEmpty()) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "文件夹集合不能为空");
            }
            newFolders = normalizeFolders(request.getFolders(), project.getWorkspacePath());
            List<ProjectFolder> currentFolders = foldersFor(project);
            foldersChanged = !foldersEquivalent(currentFolders, newFolders);
            if (foldersChanged) {
                String applyTo = normalizeApplyTo(request.getApplyTo());
                String primaryPath = primaryPathOf(newFolders);
                // 主文件夹变更时同样校验同用户主工作区不与其他项目冲突
                if (!primaryPath.equals(project.getWorkspacePath())) {
                    long duplicated = projectMapper.selectCount(Wrappers.<Project>lambdaQuery()
                            .eq(Project::getUserId, userId)
                            .eq(Project::getWorkspacePath, primaryPath)
                            .isNull(Project::getDeletedAt)
                            .ne(Project::getId, projectId));
                    if (duplicated > 0) {
                        throw new BusinessException(ResultCode.PARAM_INVALID, "该文件夹已经是一个项目");
                    }
                }
                update.set(Project::getFolders, writeFolders(newFolders));
                update.set(Project::getWorkspacePath, primaryPath);
                update.set(Project::getFoldersVersion, beforeVersion + 1);
                if ("active_sessions".equals(applyTo)) {
                    migrateActiveSessions(userId, projectId, newFolders);
                }
                writeFolderAudit(userId, projectId, beforeVersion, beforeVersion + 1,
                        newFolders.size(), applyTo);
            }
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

    @Override
    public List<String> secondaryFolders(Project project) {
        if (project == null) {
            return List.of();
        }
        List<String> result = new ArrayList<>();
        for (ProjectFolder folder : foldersFor(project)) {
            if (!folder.isPrimary() && StringUtils.hasText(folder.getPath())) {
                result.add(folder.getPath());
            }
        }
        return result;
    }

    // ---------------------------------------------------------------------
    // LA-13：文件夹集合校验 / 迁移 / 审计
    // ---------------------------------------------------------------------

    /** 规范化文件夹集合：解析+校验路径、去重、恰好一个主文件夹、数量上限。 */
    List<ProjectFolder> normalizeFolders(List<ProjectFolder> raw, String fallbackWorkspace) {
        if (raw == null || raw.isEmpty()) {
            if (!StringUtils.hasText(fallbackWorkspace)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "文件夹集合不能为空");
            }
            String normalized = workspacePathResolver.resolve(fallbackWorkspace.trim()).normalizedPath();
            return List.of(new ProjectFolder(normalized, true));
        }
        int limit = maxFolders > 0 ? maxFolders : 8;
        if (raw.size() > limit) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "文件夹数量不能超过 " + limit + " 个");
        }
        List<ProjectFolder> result = new ArrayList<>();
        Set<String> seen = new LinkedHashSet<>();
        int primaryCount = 0;
        for (ProjectFolder folder : raw) {
            if (folder == null || !StringUtils.hasText(folder.getPath())) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "文件夹路径不能为空");
            }
            String normalized = workspacePathResolver.resolve(folder.getPath().trim()).normalizedPath();
            String key = normalized.toLowerCase(Locale.ROOT);
            if (!seen.add(key)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "文件夹路径不能重复");
            }
            boolean primary = folder.isPrimary();
            if (primary) {
                primaryCount++;
            }
            result.add(new ProjectFolder(normalized, primary));
        }
        if (primaryCount != 1) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "必须且只能指定一个主文件夹");
        }
        return result;
    }

    private List<ProjectFolder> foldersFor(Project project) {
        if (project == null || isTrue(project.getIsInbox())) {
            return List.of();
        }
        String rawJson = project.getFolders();
        if (StringUtils.hasText(rawJson)) {
            List<ProjectFolder> parsed = parseFolders(rawJson);
            if (!parsed.isEmpty()) {
                return parsed;
            }
        }
        if (StringUtils.hasText(project.getWorkspacePath())) {
            return List.of(new ProjectFolder(project.getWorkspacePath(), true));
        }
        return List.of();
    }

    private List<ProjectFolder> parseFolders(String json) {
        try {
            List<?> raw = objectMapper.readValue(json, List.class);
            List<ProjectFolder> folders = new ArrayList<>();
            for (Object item : raw) {
                if (!(item instanceof Map<?, ?> map)) {
                    continue;
                }
                Object pathValue = map.get("path");
                if (pathValue == null || !StringUtils.hasText(String.valueOf(pathValue))) {
                    continue;
                }
                Object primaryValue = map.get("primary");
                boolean primary = Boolean.TRUE.equals(primaryValue)
                        || "true".equalsIgnoreCase(String.valueOf(primaryValue));
                folders.add(new ProjectFolder(String.valueOf(pathValue), primary));
            }
            return folders;
        } catch (RuntimeException e) {
            log.warn("解析项目 folders 失败，按旧 workspace_path 兼容");
            return List.of();
        }
    }

    private String writeFolders(List<ProjectFolder> folders) {
        try {
            return objectMapper.writeValueAsString(folders);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "文件夹集合序列化失败");
        }
    }

    private static String primaryPathOf(List<ProjectFolder> folders) {
        for (ProjectFolder folder : folders) {
            if (folder.isPrimary()) {
                return folder.getPath();
            }
        }
        throw new BusinessException(ResultCode.PARAM_INVALID, "必须指定一个主文件夹");
    }

    private static boolean foldersEquivalent(List<ProjectFolder> left, List<ProjectFolder> right) {
        if (left.size() != right.size()) {
            return false;
        }
        String leftPrimary = primaryPathOf(left);
        String rightPrimary = primaryPathOf(right);
        if (!leftPrimary.equalsIgnoreCase(rightPrimary)) {
            return false;
        }
        Set<String> leftPaths = new LinkedHashSet<>();
        for (ProjectFolder folder : left) {
            leftPaths.add(folder.getPath().toLowerCase(Locale.ROOT));
        }
        for (ProjectFolder folder : right) {
            if (!leftPaths.contains(folder.getPath().toLowerCase(Locale.ROOT))) {
                return false;
            }
        }
        return true;
    }

    private static String normalizeApplyTo(String raw) {
        if (!StringUtils.hasText(raw)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "文件夹集合变更时必须提供 apply_to（new_sessions_only / active_sessions）");
        }
        String value = raw.trim().toLowerCase(Locale.ROOT);
        if (!"new_sessions_only".equals(value) && !"active_sessions".equals(value)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "apply_to 只能是 new_sessions_only 或 active_sessions");
        }
        return value;
    }

    /** 迁移该分组下「进行中会话」的工作区（仅 active_sessions 时调用）。 */
    private void migrateActiveSessions(long userId, long projectId, List<ProjectFolder> newFolders) {
        if (taskMapper == null || sessionMapper == null) {
            return;
        }
        String primary = primaryPathOf(newFolders);
        List<String> extras = new ArrayList<>();
        for (ProjectFolder folder : newFolders) {
            if (!folder.isPrimary()) {
                extras.add(folder.getPath());
            }
        }
        String extraJson = null;
        if (!extras.isEmpty()) {
            try {
                extraJson = objectMapper.writeValueAsString(extras);
            } catch (RuntimeException e) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR, "会话工作区序列化失败");
            }
        }
        List<Session> sessions = sessionMapper.selectList(Wrappers.<Session>lambdaQuery()
                .eq(Session::getUserId, userId)
                .eq(Session::getProjectId, projectId)
                .eq(Session::getIsDeleted, 0));
        int migrated = 0;
        for (Session session : sessions) {
            Task latest = taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                    .eq(Task::getUserId, userId)
                    .eq(Task::getSessionId, session.getSessionId())
                    .eq(Task::getIsDeleted, 0)
                    .orderByDesc(Task::getId)
                    .last("LIMIT 1"));
            if (latest == null || !ACTIVE_TASK_STATUSES.contains(
                    latest.getStatus() == null ? "" : latest.getStatus().trim().toLowerCase(Locale.ROOT))) {
                continue;
            }
            sessionMapper.update(null, Wrappers.<Session>lambdaUpdate()
                    .eq(Session::getSessionId, session.getSessionId())
                    .eq(Session::getUserId, userId)
                    .set(Session::getWorkspacePath, primary)
                    .set(Session::getExtraWorkspacePaths, extraJson)
                    .set(Session::getUpdatedAt, LocalDateTime.now()));
            migrated++;
        }
        log.info("项目文件夹变更：迁移进行中会话 workspace project_id={} migrated={}", projectId, migrated);
    }

    private void writeFolderAudit(long userId, long projectId, int versionBefore, int versionAfter,
                                  int folderCount, String applyTo) {
        if (jdbcTemplate == null) {
            return;
        }
        try {
            String message = "project_folders_updated project_id=" + projectId
                    + " operator_user_id=" + userId
                    + " folders_version_before=" + versionBefore
                    + " folders_version_after=" + versionAfter
                    + " folder_count=" + folderCount
                    + " apply_to=" + applyTo;
            jdbcTemplate.update(
                    "INSERT INTO system_logs (user_id, level, module, message) VALUES (?, 'INFO', 'project', ?)",
                    userId, message);
        } catch (RuntimeException e) {
            log.warn("项目文件夹变更审计写入失败（不阻断变更）：project_id={} error={}",
                    projectId, e.getClass().getSimpleName());
        }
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
        inbox.setFolders(null);
        inbox.setFoldersVersion(0);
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

    ProjectItem toItem(Project project, int sessionCount, LocalDateTime lastMessageAt) {
        ProjectItem item = new ProjectItem();
        item.setId(project.getId());
        item.setName(project.getName());
        item.setWorkspacePath(project.getWorkspacePath());
        item.setFolders(foldersFor(project));
        item.setFoldersVersion(project.getFoldersVersion() == null ? 0 : project.getFoldersVersion());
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

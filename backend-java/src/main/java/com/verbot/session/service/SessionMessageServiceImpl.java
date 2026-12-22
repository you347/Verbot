package com.verbot.session.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.dto.request.SessionMessageRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.response.SessionMessageData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.TaskService;
import com.verbot.workspace.service.WorkspacePathResolver;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

/**
 * 会话内发消息实现（P4.5，逐条对应设计 §5.2 的九步事务）。
 *
 * <p>事务边界与顺序：</p>
 * <ol>
 *   <li>{@code SELECT sessions ... FOR UPDATE} 串行化同一会话（首次创建用唯一键兜底）；</li>
 *   <li>校验 / 创建 Session（首条消息必须带 agent_id / command_mode；workspace_path 可为空，
 *       为空即「默认工作区」，在本步懒创建）；</li>
 *   <li>插入 user 消息（受开关 {@code verbot.session.write-user-message} 控制，P2 阶段关闭，由 Python 写）；</li>
 *   <li>解析最新顶层任务：{@code waiting_input} 复用，非终态 40001，终态/不存在则同会话新建；</li>
 *   <li>新建任务（{@code status=created}）拿 task_id；</li>
 *   <li>回填 user 消息的 task_id（仅当第 3 步写了 user 消息）；</li>
 *   <li>更新 Session 的 last_task_id / task_count / message_count / last_message_at；</li>
 *   <li>提交事务；</li>
 *   <li>提交后（{@code afterCommit}）才派发 Python：新任务走 execute，续写走 replyInput；
 *       Python 返回「无挂起运行时 404」时降级为同会话新开一条（新事务重做 5~7）。</li>
 * </ol>
 *
 * <p><b>为什么第 9 步必须放在 afterCommit</b>：assistant 回调用 task_id 回写消息，
 * 若在事务内就调用 Python，回调可能早于 user 消息提交，产生乱序或丢消息。</p>
 *
 * <p><b>message_count 的口径</b>：只有本类真的写入 user 消息时才 +1。P2 阶段
 * {@code write-user-message=false}，user 消息由 Python 回调落库并在回调侧计数，
 * 这里若再 +1 会重复计数（设计 §9.4 明确禁止 P2 打开 Java user 写入）。</p>
 */
@Service
public class SessionMessageServiceImpl implements SessionMessageService {

    private static final Logger log = LoggerFactory.getLogger(SessionMessageServiceImpl.class);

    private static final int SESSION_ID_MAX_LENGTH = 64;

    private static final int SESSION_TITLE_MAX_LENGTH = 200;

    private static final String STATUS_ACTIVE = "active";

    private static final String STATUS_ARCHIVED = "archived";

    private static final String STATUS_WAITING_INPUT = "waiting_input";

    private static final String STATUS_EXECUTING = "executing";

    private static final String ROLE_USER = "user";

    private static final String ACTION_INPUT = "input";

    private static final String ACTION_CREATED = "created";

    private static final String SOURCE_JAVA_SEND = "java_send";

    private static final String USER_METADATA_JSON = "{\"source\":\"" + SOURCE_JAVA_SEND + "\"}";

    private static final Set<String> TERMINAL_STATUSES = Set.of("done", "cancelled", "error");

    private static final Set<String> INPUT_TYPES = Set.of("text", "voice");

    private static final Set<String> COMMAND_MODES = Set.of("plan", "goal");

    /** P0 权限语义：新顶层任务未指定权限时固定回落 workspace_write（不继承旧任务/全局危险值） */
    static final String DEFAULT_NEW_TASK_PERMISSION = "workspace_write";

    private static final Set<String> PERMISSION_MODES =
            Set.of("read_only", "workspace_write", "auto", "danger_full_access");

    private static final String NO_PENDING_RUNTIME_MARKER = "HTTP 404";

    private final SessionMapper sessionMapper;

    private final TaskMapper taskMapper;

    private final ConversationLogMapper conversationLogMapper;

    private final TaskService taskService;

    /** 失败降级 / 派发失败兜底用：必须开新事务，避免复用已提交的旧连接。 */
    private final TransactionTemplate newTransactionTemplate;

    private final boolean writeUserMessage;

    /** canonical 事件写入（WB-3b D6）：message_user_submitted 与消息/任务写入同一事务。 */
    private final EventStore eventStore;

    /** 工作区边界（V2-A2）：会话首次建任务与后续消息的 lazy 复核。 */
    private final com.verbot.task.service.WorkspacePathGuard workspacePathGuard;

    /**
     * 工作区选择解析（工作区选择卡）：空白 workspace → 默认工作区懒创建；非空 → 宿主/容器映射。
     *
     * <p>字段注入：既有单测按 8 参构造器手工实例化，不改签名；未注入时按 Guard 兜底。</p>
     */
    @org.springframework.beans.factory.annotation.Autowired(required = false)
    private WorkspacePathResolver workspacePathResolver;

    /**
     * 项目服务（2026-12-11）：首条消息带 project_id 时由项目派生工作区。
     *
     * <p>字段注入：既有单测不注入；测试不传 project_id，行为保持原样。</p>
     */
    @org.springframework.beans.factory.annotation.Autowired(required = false)
    private com.verbot.project.service.ProjectService projectService;

    public SessionMessageServiceImpl(SessionMapper sessionMapper,
                                     TaskMapper taskMapper,
                                     ConversationLogMapper conversationLogMapper,
                                     TaskService taskService,
                                     PlatformTransactionManager transactionManager,
                                     EventStore eventStore,
                                     @Value("${verbot.session.write-user-message:true}") boolean writeUserMessage,
                                     com.verbot.task.service.WorkspacePathGuard workspacePathGuard) {
        this.sessionMapper = sessionMapper;
        this.taskMapper = taskMapper;
        this.conversationLogMapper = conversationLogMapper;
        this.taskService = taskService;
        this.newTransactionTemplate = new TransactionTemplate(transactionManager);
        this.newTransactionTemplate.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRES_NEW);
        this.eventStore = eventStore;
        this.writeUserMessage = writeUserMessage;
        this.workspacePathGuard = workspacePathGuard;
    }

    /** 纯单测注入工作区解析器（生产由 Spring 字段注入）。 */
    void setWorkspacePathResolver(WorkspacePathResolver workspacePathResolver) {
        this.workspacePathResolver = workspacePathResolver;
    }

    /** 工作区解析器：未注入时按 Guard + 开发机默认根兜底（不改变既有单测行为）。 */
    private WorkspacePathResolver workspaceResolver() {
        WorkspacePathResolver resolver = workspacePathResolver;
        if (resolver == null) {
            resolver = WorkspacePathResolver.devDefaults(workspacePathGuard);
            workspacePathResolver = resolver;
        }
        return resolver;
    }

    @Override
    @Transactional
    public SessionMessageData send(String sessionId, SessionMessageRequest request) {
        return send(requireLoginUserId(), sessionId, request);
    }

    /**
     * 事务主体（显式 userId，便于单测）。
     *
     * <p>返回值里的 {@code status} 恒为 {@code executing}（契约 §6.5）：派发在
     * {@code afterCommit} 执行，此刻任务已确定进入执行态。</p>
     */
    SessionMessageData send(long userId, String sessionId, SessionMessageRequest request) {
        String sid = normalizeSessionId(sessionId);
        if (request == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请求体不能为空");
        }
        String content = request.getContent();
        if (!StringUtils.hasText(content)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "content 不能为空");
        }
        String inputType = normalizeInputType(request.getInputType());

        LocalDateTime now = LocalDateTime.now();

        // 1. 串行化：同一会话同一时刻只允许一个写路径
        Session session = selectForUpdate(sid);

        // 2. 校验 / 创建 Session
        if (session == null) {
            session = createSession(userId, sid, request, content, now);
        } else {
            validateUsableSession(userId, session, request);
        }
        final Session activeSession = session;

        // 3. user 消息（P2 阶段关闭，由 Python 落库）
        Long userLogId = writeUserMessage
                ? insertUserMessage(userId, activeSession, content, now)
                : null;

        // 4. 解析最新顶层任务
        Task latest = findLatestTopLevelTask(userId, sid);
        guardSessionAnomaly(activeSession, latest);

        Task target;
        String action;
        String commandMode;
        boolean newTopLevelTask = false;
        if (latest != null && STATUS_WAITING_INPUT.equals(latest.getStatus())) {
            // P0：等待输入 = 续写原任务，权限沿用原任务；请求里的 permission_mode 被忽略
            target = latest;
            action = ACTION_INPUT;
            commandMode = latest.getCommandMode();
        } else if (latest != null && !TERMINAL_STATUSES.contains(latest.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "该会话的最新任务仍在进行中，请等待结束或先停止");
        } else {
            // 5. 新建顶层任务（session_id 已定，status=created）
            commandMode = resolveCommandMode(request.getCommandMode(), latest);
            target = createTopLevelTask(userId, activeSession, content, inputType, commandMode, request);
            action = ACTION_CREATED;
            newTopLevelTask = true;
        }

        // 6. 回填 user 消息的 task_id
        if (userLogId != null) {
            conversationLogMapper.update(null, Wrappers.<ConversationLog>lambdaUpdate()
                    .eq(ConversationLog::getId, userLogId)
                    .eq(ConversationLog::getUserId, userId)
                    .set(ConversationLog::getTaskId, target.getId()));
        }

        // 7. 更新会话汇总字段
        updateSessionAfterMessage(userId, activeSession, target.getId(), newTopLevelTask,
                userLogId != null, now);

        // 7.5 canonical 事件（WB-3b D6）：message_user_submitted 与消息/任务同事务。
        //     write-user-message=true 时引用 conversation_logs.message_id；
        //     false（回滚开关）时引用 tasks.input_text（content_origin=task_input_text）。
        appendUserSubmittedEvent(activeSession, target.getId(), content, inputType,
                commandMode, userLogId);

        // 8/9. 提交后派发 Python
        long taskId = target.getId();
        String actionForDispatch = action;
        String commandModeForDispatch = commandMode;
        registerAfterCommit(() -> dispatchAfterCommit(userId, activeSession, actionForDispatch, taskId,
                content, inputType, commandModeForDispatch, userLogId));

        return new SessionMessageData(sid, taskId, STATUS_EXECUTING, action);
    }

    // ---------------------------------------------------------------------
    // 第 1~7 步
    // ---------------------------------------------------------------------

    private Session selectForUpdate(String sessionId) {
        return sessionMapper.selectOne(Wrappers.<Session>lambdaQuery()
                .eq(Session::getSessionId, sessionId)
                .last("FOR UPDATE"));
    }

    private Session createSession(long userId,
                                  String sessionId,
                                  SessionMessageRequest request,
                                  String content,
                                  LocalDateTime now) {
        if (request.getAgentId() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "首次创建会话时 agent_id 不能为空");
        }
        if (!StringUtils.hasText(request.getCommandMode())) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "首次创建会话时 command_mode 不能为空");
        }

        // 2026-12-11：项目模式优先级最高 —— 由项目派生工作区，未归档项目禁止新建任务。
        Long projectId = request.getProjectId();
        String projectWorkspace = null;
        com.verbot.project.entity.Project projectEntity = null;
        if (projectId != null) {
            if (projectService == null) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "项目功能未启用");
            }
            projectEntity = projectService.requireTaskProject(userId, projectId);
            projectWorkspace = projectEntity.getWorkspacePath();
        }

        // V2-A2 + 工作区选择卡：会话首次建任务保存 canonical workspace；失败不插 session 行。
        // 空白 workspace 不再报错：默认工作区在「第一次发送消息」的这一刻懒创建
        // （yyyyMMdd-HHmmss-xxxx），一次请求只建一次，重试复用已存在的同名目录。
        String canonicalWorkspace = workspaceResolver()
                .resolveForCreate(projectWorkspace != null ? projectWorkspace : request.getWorkspacePath())
                .normalizedPath();
        if (projectId == null && projectService != null) {
            // 兼容只传 workspace_path 的旧调用方：按工作区反查项目，避免落到未归档。
            var matched = projectService.findByWorkspace(userId, canonicalWorkspace);
            if (matched != null) {
                projectId = matched.getId();
                projectEntity = matched;
            }
        }

        Session session = new Session();
        session.setSessionId(sessionId);
        session.setUserId(userId);
        session.setAgentId(request.getAgentId());
        session.setProjectId(projectId);
        session.setWorkspacePath(canonicalWorkspace);
        // LA-13：会话创建时继承项目关联文件夹集合（主文件夹写 workspace_path，其余写快照）
        if (projectEntity != null && projectService != null) {
            java.util.List<String> extraFolders = projectService.secondaryFolders(projectEntity);
            if (!extraFolders.isEmpty()) {
                session.setExtraWorkspacePaths(writeJsonStringList(extraFolders));
            }
        }
        session.setTitle(deriveSessionTitle(content));
        session.setStatus(STATUS_ACTIVE);
        session.setPinned(0);
        session.setTaskCount(0);
        session.setMessageCount(0);
        session.setIsDeleted(0);
        session.setCreatedAt(now);
        session.setUpdatedAt(now);
        try {
            sessionMapper.insert(session);
            return session;
        } catch (DuplicateKeyException e) {
            // 首次创建的唯一键兜底：并发下另一个请求已插入同一 session_id
            Session existing = selectForUpdate(sessionId);
            if (existing == null) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "会话创建冲突，请重试");
            }
            validateUsableSession(userId, existing, request);
            return existing;
        }
    }

    /** LA-13：写入 session.extra_workspace_paths 的最小 JSON 字符串数组序列化。 */
    private static String writeJsonStringList(java.util.List<String> values) {
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < values.size(); i++) {
            if (i > 0) {
                sb.append(',');
            }
            sb.append('"');
            for (char ch : String.valueOf(values.get(i)).toCharArray()) {
                switch (ch) {
                    case '\\' -> sb.append("\\\\");
                    case '"' -> sb.append("\\\"");
                    case '\n' -> sb.append("\\n");
                    case '\r' -> sb.append("\\r");
                    case '\t' -> sb.append("\\t");
                    default -> sb.append(ch);
                }
            }
            sb.append('"');
        }
        sb.append(']');
        return sb.toString();
    }

    private void validateUsableSession(long userId, Session session, SessionMessageRequest request) {
        if (!Objects.equals(session.getUserId(), userId)
                || (session.getIsDeleted() != null && session.getIsDeleted() == 1)) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        if (STATUS_ARCHIVED.equals(session.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "会话已归档，请先恢复或新建会话");
        }
        if (request.getAgentId() != null && !Objects.equals(request.getAgentId(), session.getAgentId())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "agent_id 与会话绑定的 Agent 不一致");
        }
        if (request.getProjectId() != null && !Objects.equals(request.getProjectId(), session.getProjectId())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "project_id 与会话绑定的项目不一致");
        }
        // V2-A2：旧会话 lazy 复核；请求携带 workspace 时按 canonical 比较（大小写/尾斜杠不误判）。
        String sessionWorkspace = workspacePathGuard.normalizeWorkspace(session.getWorkspacePath());
        if (StringUtils.hasText(request.getWorkspacePath())) {
            // 请求侧可能是原生选择器给的宿主路径：先映射成容器路径再比较
            String requested = workspaceResolver()
                    .resolve(request.getWorkspacePath()).normalizedPath();
            if (!workspacePathGuard.sameCanonical(requested, sessionWorkspace)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "workspace_path 与会话绑定的工作区不一致");
            }
        }
    }

    private Long insertUserMessage(long userId, Session session, String content, LocalDateTime now) {
        ConversationLog row = new ConversationLog();
        row.setUserId(userId);
        row.setAgentId(session.getAgentId());
        row.setSessionId(session.getSessionId());
        row.setRole(ROLE_USER);
        row.setContent(content);
        row.setMetadata(USER_METADATA_JSON);
        row.setCreatedAt(now);
        row.setUpdatedAt(now);
        conversationLogMapper.insert(row);
        return row.getId();
    }

    private Task findLatestTopLevelTask(long userId, String sessionId) {
        return taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                .eq(Task::getUserId, userId)
                .eq(Task::getSessionId, sessionId)
                .eq(Task::getIsDeleted, 0)
                .isNull(Task::getParentTaskId)
                .orderByDesc(Task::getId)
                .last("LIMIT 1"));
    }

    /**
     * 数据异常兜底（设计 §6.8）：{@code sessions.last_task_id} 必须指向顶层任务。
     *
     * <p>仅当已无顶层任务、但 last_task_id 仍指向一条子任务时才判定为脏数据，
     * 其余情况（last_task_id 为空、任务已软删）按「重新开一条」处理。</p>
     */
    private void guardSessionAnomaly(Session session, Task latest) {
        if (latest != null || session.getLastTaskId() == null) {
            return;
        }
        Task lastTask = taskMapper.selectById(session.getLastTaskId());
        if (lastTask != null && lastTask.getParentTaskId() != null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "会话数据异常：last_task_id 不是顶层任务");
        }
    }

    private Task createTopLevelTask(long userId,
                                    Session session,
                                    String content,
                                    String inputType,
                                    String commandMode,
                                    SessionMessageRequest request) {
        TaskCreateRequest create = buildCreateRequest(session, content, inputType, commandMode, request);
        TaskCreateData created = taskService.create(userId, create);
        return taskMapper.selectById(created.getTaskId());
    }

    private TaskCreateRequest buildCreateRequest(Session session,
                                                 String content,
                                                 String inputType,
                                                 String commandMode,
                                                 SessionMessageRequest request) {
        TaskCreateRequest create = new TaskCreateRequest();
        create.setAgentId(session.getAgentId());
        create.setWorkspacePath(session.getWorkspacePath());
        create.setInputText(content);
        create.setInputType(inputType);
        create.setCommandMode(commandMode);
        create.setSessionId(session.getSessionId());
        if (request != null) {
            create.setAttachments(request.getAttachments());
            create.setTokenBudget(request.getTokenBudget());
        }
        // P0：新顶层任务权限只认本次请求；空/缺省默认 workspace_write，不读取旧任务权限
        create.setPermissionMode(resolveNewTaskPermissionMode(request));
        return create;
    }

    /**
     * 解析新顶层任务的权限来源：
     * - 请求显式携带且合法 → 采用（完全访问只作用于本次新任务，不落会话/后续任务）；
     * - 空白/缺省（含 404 降级新开）→ 默认 workspace_write；
     * - 非法枚举 → 40001 fail-closed。
     */
    private String resolveNewTaskPermissionMode(SessionMessageRequest request) {
        String raw = request == null ? null : request.getPermissionMode();
        if (!StringUtils.hasText(raw)) {
            return DEFAULT_NEW_TASK_PERMISSION;
        }
        String mode = raw.trim().toLowerCase(java.util.Locale.ROOT);
        if (!PERMISSION_MODES.contains(mode)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "permission_mode 仅支持 read_only/workspace_write/auto/danger_full_access");
        }
        return mode;
    }

    private void updateSessionAfterMessage(long userId,
                                           Session session,
                                           long taskId,
                                           boolean newTopLevelTask,
                                           boolean countMessage,
                                           LocalDateTime now) {
        int taskCount = session.getTaskCount() != null ? session.getTaskCount() : 0;
        int messageCount = session.getMessageCount() != null ? session.getMessageCount() : 0;
        LambdaUpdateWrapper<Session> update = Wrappers.<Session>lambdaUpdate()
                .eq(Session::getSessionId, session.getSessionId())
                .eq(Session::getUserId, userId)
                .set(Session::getLastTaskId, taskId)
                .set(Session::getLastMessageAt, now)
                .set(Session::getUpdatedAt, now);
        if (newTopLevelTask) {
            update.set(Session::getTaskCount, taskCount + 1);
        }
        if (countMessage) {
            update.set(Session::getMessageCount, messageCount + 1);
        }
        sessionMapper.update(null, update);
    }

    /**
     * 写 {@code message_user_submitted} canonical 事件（WB-3b D6）。
     *
     * <p>事件只存引用：{@code message_id}（write-user-message=true 时）/长度/sha256/
     * 来源；正文留在 {@code conversation_logs}（或 {@code tasks.input_text}）。
     * 与消息/任务写入同一事务——事件失败会让本次发送回滚（关键事件 fail-closed）。</p>
     *
     * <p>双写边界：普通 user 消息只由本类写；steer 的 user 消息由 Python 回调
     * （role=user + metadata.steered）经 CallbackServiceImpl 写。两条路径互不重叠，
     * 本方法不会为 steer 写消息（steer 走 TaskSteerService，不经过本类）。</p>
     */
    private void appendUserSubmittedEvent(Session session,
                                          long taskId,
                                          String content,
                                          String inputType,
                                          String commandMode,
                                          Long userLogId) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("message_id", userLogId);
        payload.put("session_id", session.getSessionId());
        payload.put("content_chars", content == null ? 0 : content.length());
        payload.put("content_sha256", sha256Hex(content));
        payload.put("content_origin", userLogId != null ? "conversation_log" : "task_input_text");
        payload.put("input_type", inputType);
        payload.put("command_mode", commandMode);
        String semanticKey = userLogId == null
                ? null   // 未落消息行时没有稳定 occurrence 键，只写 envelope
                : "message:user:" + taskId + ":" + userLogId;
        eventStore.appendBusinessEvent(new EventStore.BusinessEvent(
                taskId, null, "message_user_submitted", toJson(payload), "user",
                null, semanticKey, LocalDateTime.now()));
    }

    private static String toJson(Map<String, Object> payload) {
        StringBuilder json = new StringBuilder("{");
        boolean first = true;
        for (Map.Entry<String, Object> entry : payload.entrySet()) {
            if (!first) {
                json.append(',');
            }
            first = false;
            json.append('"').append(entry.getKey()).append("\":");
            Object value = entry.getValue();
            if (value == null) {
                json.append("null");
            } else if (value instanceof Number || value instanceof Boolean) {
                json.append(value);
            } else {
                json.append('"').append(String.valueOf(value)
                        .replace("\\", "\\\\").replace("\"", "\\\"")).append('"');
            }
        }
        return json.append('}').toString();
    }

    private static String sha256Hex(String value) {
        if (value == null) {
            return null;
        }
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(digest.digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 摘要不可用", e);
        }
    }

    // ---------------------------------------------------------------------
    // 第 9 步：提交后派发
    // ---------------------------------------------------------------------

    /**
     * 提交后派发：新任务 execute、续写 replyInput；404「无挂起运行时」降级为同会话新开。
     *
     * <p>抛出的异常会透传给调用方（事务已提交，数据不回滚），前端可据错误重试
     * {@code POST /api/v1/tasks/{id}/execute}。</p>
     */
    private void dispatchAfterCommit(long userId,
                                     Session session,
                                     String action,
                                     long taskId,
                                     String content,
                                     String inputType,
                                     String commandMode,
                                     Long userLogId) {
        try {
            if (ACTION_CREATED.equals(action)) {
                taskService.execute(userId, taskId);
                return;
            }
            try {
                taskService.replyInput(userId, taskId, inputRequest(content, inputType));
            } catch (BusinessException e) {
                if (!isNoPendingRuntime(e)) {
                    throw e;
                }
                log.warn("Python 无挂起运行时（task_id={}），降级为同会话新开一条任务", taskId);
                degradeToNewTask(userId, session, content, inputType, commandMode, userLogId);
            }
        } catch (RuntimeException e) {
            log.error("会话消息派发失败：session_id={} task_id={} action={}",
                    session.getSessionId(), taskId, action, e);
            throw e;
        }
    }

    private boolean isNoPendingRuntime(BusinessException e) {
        String message = e.getMessage();
        return message != null && message.contains(NO_PENDING_RUNTIME_MARKER);
    }

    /** 续写请求体：{@code TaskInputRequest} 只有无参构造，统一由此组装。 */
    private static TaskInputRequest inputRequest(String content, String inputType) {
        TaskInputRequest request = new TaskInputRequest();
        request.setContent(content);
        request.setInputType(inputType);
        return request;
    }

    /**
     * 降级：同会话新开一条顶层任务（新事务重做「建任务 → 回填 task_id → 会话计数」）。
     *
     * <p>user 消息已在第一个事务里落库，这里只补 task_count 与 last_task_id，
     * 不重复累加 message_count。</p>
     */
    private void degradeToNewTask(long userId,
                                  Session session,
                                  String content,
                                  String inputType,
                                  String commandMode,
                                  Long userLogId) {
        Long newTaskId = newTransactionTemplate.execute(status -> {
            TaskCreateRequest create = buildCreateRequest(session, content, inputType, commandMode, null);
            TaskCreateData created = taskService.create(userId, create);
            long taskId = created.getTaskId();

            if (userLogId != null) {
                conversationLogMapper.update(null, Wrappers.<ConversationLog>lambdaUpdate()
                        .eq(ConversationLog::getId, userLogId)
                        .eq(ConversationLog::getUserId, userId)
                        .set(ConversationLog::getTaskId, taskId));
            }

            Session current = sessionMapper.selectById(session.getSessionId());
            int taskCount = current != null && current.getTaskCount() != null ? current.getTaskCount() : 0;
            LocalDateTime now = LocalDateTime.now();
            sessionMapper.update(null, Wrappers.<Session>lambdaUpdate()
                    .eq(Session::getSessionId, session.getSessionId())
                    .eq(Session::getUserId, userId)
                    .set(Session::getTaskCount, taskCount + 1)
                    .set(Session::getLastTaskId, taskId)
                    .set(Session::getUpdatedAt, now));
            return taskId;
        });
        if (newTaskId != null) {
            taskService.execute(userId, newTaskId);
        }
    }

    private void registerAfterCommit(Runnable dispatch) {
        if (!TransactionSynchronizationManager.isSynchronizationActive()) {
            dispatch.run();
            return;
        }
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override
            public void afterCommit() {
                dispatch.run();
            }
        });
    }

    // ---------------------------------------------------------------------
    // 校验与归一化
    // ---------------------------------------------------------------------

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    private String normalizeSessionId(String sessionId) {
        if (!StringUtils.hasText(sessionId)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "session_id 不能为空");
        }
        String trimmed = sessionId.trim();
        if (trimmed.length() > SESSION_ID_MAX_LENGTH) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "session_id 不能超过 " + SESSION_ID_MAX_LENGTH + " 个字符");
        }
        return trimmed;
    }

    private String normalizeInputType(String inputType) {
        if (!StringUtils.hasText(inputType) || !INPUT_TYPES.contains(inputType.trim())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "input_type 仅支持 text/voice");
        }
        return inputType.trim();
    }

    private String resolveCommandMode(String commandMode, Task latest) {
        if (StringUtils.hasText(commandMode)) {
            String trimmed = commandMode.trim();
            if (!COMMAND_MODES.contains(trimmed)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "command_mode 仅支持 plan/goal");
            }
            return trimmed;
        }
        if (latest != null && StringUtils.hasText(latest.getCommandMode())) {
            return latest.getCommandMode();
        }
        throw new BusinessException(ResultCode.PARAM_INVALID,
                "command_mode 不能为空（会话内首个任务需指定 plan / goal）");
    }

    private String deriveSessionTitle(String content) {
        String trimmed = content.strip();
        return trimmed.length() > SESSION_TITLE_MAX_LENGTH
                ? trimmed.substring(0, SESSION_TITLE_MAX_LENGTH)
                : trimmed;
    }
}
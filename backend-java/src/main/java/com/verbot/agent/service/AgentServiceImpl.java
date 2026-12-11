package com.verbot.agent.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.client.dto.AgentDraftPayload;
import com.verbot.agent.client.dto.AgentStartPayload;
import com.verbot.agent.dto.request.AgentCreateRequest;
import com.verbot.agent.dto.request.AgentDraftRequest;
import com.verbot.agent.dto.request.AgentUpdateRequest;
import com.verbot.agent.dto.response.AgentActionData;
import com.verbot.agent.dto.response.AgentCandidate;
import com.verbot.agent.dto.response.AgentDeleteData;
import com.verbot.agent.dto.response.AgentDetail;
import com.verbot.agent.dto.response.AgentDraftData;
import com.verbot.agent.dto.response.AgentDraftDefinition;
import com.verbot.agent.dto.response.AgentDraftIOSchema;
import com.verbot.agent.dto.response.AgentListItem;
import com.verbot.agent.dto.response.AgentRealtimeStatus;
import com.verbot.agent.dto.response.AgentRestoreData;
import com.verbot.agent.dto.response.AgentStatusData;
import com.verbot.agent.dto.response.TrashAgentItem;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.entity.AgentWorkflowSkill;
import com.verbot.agent.entity.WorkflowSkill;
import com.verbot.agent.mapper.AgentWorkflowSkillMapper;
import com.verbot.agent.mapper.WorkflowSkillMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.agent.support.AgentModelResolver;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;
import com.verbot.mcp.service.McpServerService;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.workspace.service.WorkspaceService;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import tools.jackson.databind.ObjectMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Agent 服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：所有查询/写入强制带 {@code user_id}（越权即 404 {@code AGENT_NOT_FOUND}）；</li>
 *   <li>软删除：写入 {@code is_deleted=1} 且 {@code expire_at=NOW()+2 天}（宽限期 2 天）；</li>
 *   <li>启停：写 {@code agent_configs.status}（持久状态）并调 Python
 *       （{@code /api/v1/agents/{agent_id}/start|stop}，带 {@code X-Internal-Key}）；</li>
 *   <li>实时状态：{@code GET /api/v1/agents/status} 直连 Redis 读
 *       {@code agent:status:{user_id}:{agent_id}}，<b>不</b>调 Python、<b>不</b>查
 *       {@code agent_configs.status}；Hash 的 {@code updated_at} 超过
 *       {@code verbot.agent.status.stale-seconds}（默认 90s）时对外回落 {@code idle}，
 *       <b>不修改 Redis</b>（R-10）；</li>
 *   <li>API Key：解密后仅在内存中短暂存在，仅用于下发 Python，不落盘、不写日志、不返回前端。</li>
 * </ul>
 *
 * <p>安全说明：错误码仅复用冻结的 {@link ResultCode}，未新增码值；解密失败会由
 * {@link AesUtils} 抛 50001，本类不吞异常、不返回伪造结果。</p>
 */
@Service
public class AgentServiceImpl implements AgentService {

    private static final Logger log = LoggerFactory.getLogger(AgentServiceImpl.class);

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 100;

    private static final int DEFAULT_MAX_TURNS = 20;

    /** Agent 名称长度上限（与 AgentCreateRequest.name 校验一致）。 */
    private static final int DRAFT_NAME_MAX_LEN = 50;

    /** 职能描述长度上限（与 AgentCreateRequest.roleDescription 校验一致）。 */
    private static final int DRAFT_DUTY_MAX_LEN = 500;

    /** 兜底草稿的默认错误处理策略。 */
    private static final String DRAFT_FALLBACK_ERROR_POLICY =
            "执行失败时记录错误并返回可读信息，不静默中断。";

    private static final BigDecimal DEFAULT_TEMPERATURE = new BigDecimal("0.70");

    private static final long TRASH_GRACE_DAYS = 2L;

    private static final String STATUS_IDLE = "idle";

    private static final String STATUS_RUNNING = "running";

    private static final String REDIS_STATUS_KEY_PREFIX = "agent:status:";

    /**
     * Redis 状态心跳新鲜度阈值（秒，R-10）。
     *
     * <p>Python 写 {@code agent:status} Hash 时携带 {@code updated_at}（UTC ISO-8601）并随心跳
     * 刷新；Hash 自身可能没有 TTL（历史实现），进程被杀后键会一直保留「执行中」。
     * Java 读取时按此阈值兜底：超过阈值的状态视为过期，对外回落 {@code idle}
     * （只读、不修改 Redis）。默认 90s＞心跳 30s，正常执行不会瞬间变 idle。</p>
     */
    @Value("${verbot.agent.status.stale-seconds:90}")
    private int statusStaleSeconds = 90;

    private final AgentMapper agentMapper;

    private final AgentSkillMapper agentSkillMapper;

    @org.springframework.beans.factory.annotation.Autowired(required = false)
    private SkillMapper toolCatalogMapper;

    @org.springframework.beans.factory.annotation.Autowired(required = false)
    private AgentWorkflowSkillMapper agentWorkflowSkillMapper;

    @org.springframework.beans.factory.annotation.Autowired(required = false)
    private WorkflowSkillMapper workflowSkillMapper;

    private final ApiKeyMapper apiKeyMapper;

    private final ModelMapper modelMapper;

    private final TaskMapper taskMapper;

    private final PythonInternalClient pythonInternalClient;

    private final AesUtils aesUtils;

    private final AgentConfigAssembler agentConfigAssembler;

    private final RedisTemplate<String, String> redisTemplate;

    private final ObjectMapper objectMapper;

    private final WorkspaceService workspaceService;

    /**
     * MCP 服务器绑定（2026-12-11）：字段注入 + required=false，保持既有构造函数签名，
     * 单测未注入时按「无绑定」处理。
     */
    @org.springframework.beans.factory.annotation.Autowired(required = false)
    private McpServerService mcpServerService;

    public AgentServiceImpl(AgentMapper agentMapper,
                            AgentSkillMapper agentSkillMapper,
                            ApiKeyMapper apiKeyMapper,
                            ModelMapper modelMapper,
                            TaskMapper taskMapper,
                            PythonInternalClient pythonInternalClient,
                            AesUtils aesUtils,
                            AgentConfigAssembler agentConfigAssembler,
                            @Qualifier("verbotRedisTemplate") RedisTemplate<String, String> redisTemplate,
                            ObjectMapper objectMapper,
                            WorkspaceService workspaceService) {
        this.agentMapper = agentMapper;
        this.agentSkillMapper = agentSkillMapper;
        this.apiKeyMapper = apiKeyMapper;
        this.modelMapper = modelMapper;
        this.taskMapper = taskMapper;
        this.pythonInternalClient = pythonInternalClient;
        this.aesUtils = aesUtils;
        this.agentConfigAssembler = agentConfigAssembler;
        this.redisTemplate = redisTemplate;
        this.objectMapper = objectMapper;
        this.workspaceService = workspaceService;
    }

    // ---------------------------------------------------------------------
    // 对外接口：从登录态取 userId 后委托给带 userId 的内部实现（便于单测）
    // ---------------------------------------------------------------------

    @Override
    public PageResult<AgentListItem> list(int page, int size, String status, boolean includeDeleted) {
        return list(requireLoginUserId(), page, size, status, includeDeleted);
    }

    @Override
    public AgentDetail getDetail(long agentId) {
        return getDetail(requireLoginUserId(), agentId);
    }

    @Override
    public AgentDetail create(AgentCreateRequest request) {
        return create(requireLoginUserId(), request);
    }

    @Override
    public AgentDraftData draft(AgentDraftRequest request) {
        String description = request.getDescription() == null ? "" : request.getDescription().strip();
        if (description.isEmpty()) {
            return new AgentDraftData(buildFallbackDraft(description), true);
        }
        try {
            AgentDraftData data = pythonInternalClient.draftAgent(
                    new AgentDraftPayload(description, request.getLanguage()));
            if (data == null || data.getDraft() == null) {
                log.warn("自然语言创建 Agent：Python 返回空草稿，转本地兜底");
                return new AgentDraftData(buildFallbackDraft(description), true);
            }
            return data;
        } catch (BusinessException e) {
            log.warn("自然语言创建 Agent：调用 Python 草稿接口失败，转本地兜底：{}", e.getMessage());
            return new AgentDraftData(buildFallbackDraft(description), true);
        }
    }

    /**
     * 构造本地兜底草稿（Python 不可用 / 返回空时使用，不阻塞创建）。
     *
     * <p>与 Python {@code build_fallback_draft} 保持一致：仍<b>包含</b>输入/输出 JSON Schema，
     * 并保留用户原始描述作为 {@code duty}，供前端预览编辑（M1-B 陷阱②③）。</p>
     */
    private AgentDraftDefinition buildFallbackDraft(String description) {
        String text = description == null ? "" : description.strip();
        AgentDraftDefinition draft = new AgentDraftDefinition();
        draft.setName(deriveDraftName(text));
        draft.setDuty(clipDraftDuty(text));
        draft.setCapabilities(List.of());
        draft.setBoundaries(List.of());
        draft.setTools(List.of());
        draft.setMemoryScope("private");
        draft.setCommPermissions(Map.of());
        draft.setIoSchema(defaultIoSchema());
        draft.setDoneConditions(List.of());
        draft.setErrorPolicy(DRAFT_FALLBACK_ERROR_POLICY);
        return draft;
    }

    /** 从描述首行派生合法（非空、≤50 字）的 Agent 名称。 */
    private String deriveDraftName(String description) {
        String firstLine = description == null || description.isEmpty()
                ? "" : description.split("\\R", 2)[0].strip();
        String candidate = stripTrailingPunctuation(firstLine);
        if (candidate.isEmpty()) {
            candidate = "新 Agent";
        }
        return candidate.length() > DRAFT_NAME_MAX_LEN
                ? candidate.substring(0, DRAFT_NAME_MAX_LEN) : candidate;
    }

    /** 裁剪描述为职能文本（≤500 字，空则给默认文案）。 */
    private String clipDraftDuty(String description) {
        if (description == null || description.isEmpty()) {
            return "由用户描述创建的 Agent";
        }
        return description.length() > DRAFT_DUTY_MAX_LEN
                ? description.substring(0, DRAFT_DUTY_MAX_LEN) : description;
    }

    private String stripTrailingPunctuation(String value) {
        return value.replaceAll("[。！？.!?，,;；]+$", "").strip();
    }

    private AgentDraftIOSchema defaultIoSchema() {
        AgentDraftIOSchema ioSchema = new AgentDraftIOSchema();
        ioSchema.setInput(defaultJsonSchema());
        ioSchema.setOutput(defaultJsonSchema());
        return ioSchema;
    }

    private Map<String, Object> defaultJsonSchema() {
        return Map.of("type", "object", "properties", Map.of(), "additionalProperties", true);
    }

    @Override
    public AgentDetail update(long agentId, AgentUpdateRequest request) {
        return update(requireLoginUserId(), agentId, request);
    }

    @Override
    public AgentDeleteData delete(long agentId) {
        return delete(requireLoginUserId(), agentId);
    }

    @Override
    public PageResult<TrashAgentItem> listTrash(int page, int size) {
        return listTrash(requireLoginUserId(), page, size);
    }

    @Override
    public AgentRestoreData restore(long agentId) {
        return restore(requireLoginUserId(), agentId);
    }

    @Override
    public AgentActionData start(long agentId) {
        return start(requireLoginUserId(), agentId);
    }

    @Override
    public AgentActionData stop(long agentId) {
        return stop(requireLoginUserId(), agentId);
    }

    @Override
    public AgentStatusData status() {
        return status(requireLoginUserId());
    }

    @Override
    public List<AgentCandidate> findCandidates(String infoType, String capabilityTag) {
        return findCandidates(requireLoginUserId(), infoType, capabilityTag);
    }

    // ---------------------------------------------------------------------
    // 内部实现（显式 userId，便于单元测试；生产由上方方法注入登录态 userId）
    // ---------------------------------------------------------------------

    PageResult<AgentListItem> list(long userId, int page, int size, String status, boolean includeDeleted) {
        int p = normalizePage(page);
        int s = normalizeSize(size);
        LambdaQueryWrapper<Agent> wrapper = Wrappers.<Agent>lambdaQuery().eq(Agent::getUserId, userId);
        if (!includeDeleted) {
            wrapper.eq(Agent::getIsDeleted, false);
        }
        if (StringUtils.hasText(status)) {
            wrapper.eq(Agent::getStatus, status);
        }
        long total = agentMapper.selectCount(wrapper);
        wrapper.orderByDesc(Agent::getCreatedAt);
        List<AgentListItem> records = agentMapper.selectList(wrapper.last(buildLimitSql(p, s)))
                .stream().map(this::toListItem).toList();
        return PageResult.of(records, total, p, s);
    }

    AgentDetail getDetail(long userId, long agentId) {
        return buildDetail(userId, agentId);
    }

    @Transactional
    AgentDetail create(long userId, AgentCreateRequest request) {
        ensureNameAvailable(userId, request.getName(), null);
        ensureApiKeyOwned(userId, request.getApiKeyId());

        Agent agent = new Agent();
        agent.setUserId(userId);
        agent.setName(request.getName());
        agent.setRoleDescription(request.getRoleDescription());
        agent.setSystemPrompt(request.getSystemPrompt());
        agent.setApiKeyId(request.getApiKeyId());
        agent.setModelName(request.getModelName());
        if (request.getModelId() != null) {
            Model model = requireActiveOwnedModel(userId, request.getModelId());
            agent.setModelId(model.getId());
            agent.setApiKeyId(model.getApiKeyId());
            agent.setModelName(model.getModelName());
        }
        agent.setMaxTurns(request.getMaxTurns() != null ? request.getMaxTurns() : DEFAULT_MAX_TURNS);
        agent.setMaxContextTokens(normalizeMaxContextTokens(request.getMaxContextTokens()));
        agent.setAvatarType(normalizeOptionalText(request.getAvatarType()));
        agent.setAvatarColor(normalizeOptionalText(request.getAvatarColor()));
        agent.setMemoryEnabled(request.getMemoryEnabled() != null ? request.getMemoryEnabled() : Boolean.TRUE);
        agent.setTemperature(request.getTemperature() != null ? request.getTemperature() : DEFAULT_TEMPERATURE);
        agent.setWorkspacePath(request.getWorkspacePath());
        agent.setWorkspaceId(resolveWorkspaceId(userId, request.getWorkspaceId()));
        agent.setCapabilityContract(serializeJson(request.getCapabilityContract()));
        agent.setCapabilityTags(serializeJson(request.getCapabilityTags()));
        agent.setInfoTypes(serializeJson(request.getInfoTypes()));
        agent.setCommPermissions(serializeJson(request.getCommPermissions()));
        agent.setStatus(STATUS_IDLE);
        agent.setIsDeleted(false);
        agentMapper.insert(agent);

        replaceTools(agent.getId(), request.getToolIds());
        replaceWorkflowSkills(agent.getId(), request.getSkillIds());
        return buildDetail(userId, agent.getId());
    }

    @Transactional
    AgentDetail update(long userId, long agentId, AgentUpdateRequest request) {
        findOwnedAgent(userId, agentId, true);

        Agent update = new Agent();
        update.setId(agentId);
        boolean changed = false;
        boolean clearModelId = false;
        boolean clearMaxContext = false;
        boolean clearThinkingLevel = false;
        boolean clearAvatarType = false;
        boolean clearAvatarColor = false;
        if (request.getName() != null) {
            ensureNameAvailable(userId, request.getName(), agentId);
            update.setName(request.getName());
            changed = true;
        }
        if (request.getRoleDescription() != null) {
            update.setRoleDescription(request.getRoleDescription());
            changed = true;
        }
        if (request.getSystemPrompt() != null) {
            update.setSystemPrompt(request.getSystemPrompt());
            changed = true;
        }
        if (request.getModelId() != null) {
            // 选模型：模型归属 Key 覆盖请求里的 apiKeyId，并同步 model_name 兼容列
            Model model = requireActiveOwnedModel(userId, request.getModelId());
            update.setModelId(model.getId());
            update.setApiKeyId(model.getApiKeyId());
            update.setModelName(model.getModelName());
            changed = true;
        } else if (request.getApiKeyId() != null) {
            // 只改 Key：旧模型绑定失效，需清空 model_id（updateById 忽略 null，故单独置空）
            ensureApiKeyOwned(userId, request.getApiKeyId());
            update.setApiKeyId(request.getApiKeyId());
            clearModelId = true;
            changed = true;
        }
        if (request.getModelName() != null) {
            update.setModelName(request.getModelName());
            changed = true;
        }
        if (request.getMaxTurns() != null) {
            update.setMaxTurns(request.getMaxTurns());
            changed = true;
        }
        if (request.getMaxContextTokens() != null) {
            if (request.getMaxContextTokens() == 0) {
                clearMaxContext = true;
            } else {
                update.setMaxContextTokens(normalizeMaxContextTokens(request.getMaxContextTokens()));
                changed = true;
            }
        }
        if (request.getThinkingLevel() != null) {
            String thinkingLevel = normalizeOptionalText(request.getThinkingLevel());
            if (thinkingLevel == null) {
                clearThinkingLevel = true;
            } else {
                update.setThinkingLevel(requireThinkingLevel(thinkingLevel));
                changed = true;
            }
        }
        if (request.getAvatarType() != null) {
            String avatarType = normalizeOptionalText(request.getAvatarType());
            if (avatarType == null) {
                clearAvatarType = true;
            } else {
                update.setAvatarType(avatarType);
                changed = true;
            }
        }
        if (request.getAvatarColor() != null) {
            String avatarColor = normalizeOptionalText(request.getAvatarColor());
            if (avatarColor == null) {
                clearAvatarColor = true;
            } else {
                update.setAvatarColor(avatarColor);
                changed = true;
            }
        }
        if (request.getMemoryEnabled() != null) {
            update.setMemoryEnabled(request.getMemoryEnabled());
            changed = true;
        }
        if (request.getTemperature() != null) {
            update.setTemperature(request.getTemperature());
            changed = true;
        }
        if (request.getWorkspacePath() != null) {
            update.setWorkspacePath(request.getWorkspacePath());
            changed = true;
        }
        if (request.getCapabilityContract() != null) {
            update.setCapabilityContract(serializeJson(request.getCapabilityContract()));
            changed = true;
        }
        if (request.getCapabilityTags() != null) {
            update.setCapabilityTags(serializeJson(request.getCapabilityTags()));
            changed = true;
        }
        if (request.getInfoTypes() != null) {
            update.setInfoTypes(serializeJson(request.getInfoTypes()));
            changed = true;
        }
        if (request.getCommPermissions() != null) {
            update.setCommPermissions(serializeJson(request.getCommPermissions()));
            changed = true;
        }
        if (changed) {
            agentMapper.updateById(update);
        }
        if (clearModelId || clearMaxContext || clearThinkingLevel || clearAvatarType || clearAvatarColor) {
            var wrapper = Wrappers.<Agent>lambdaUpdate()
                    .eq(Agent::getId, agentId)
                    .eq(Agent::getUserId, userId);
            if (clearModelId) {
                wrapper.set(Agent::getModelId, null);
            }
            if (clearMaxContext) {
                wrapper.set(Agent::getMaxContextTokens, null);
            }
            if (clearThinkingLevel) {
                wrapper.set(Agent::getThinkingLevel, null);
            }
            if (clearAvatarType) {
                wrapper.set(Agent::getAvatarType, null);
            }
            if (clearAvatarColor) {
                wrapper.set(Agent::getAvatarColor, null);
            }
            agentMapper.update(null, wrapper);
        }
        if (request.getToolIds() != null) {
            replaceTools(agentId, request.getToolIds());
        }
        if (request.getSkillIds() != null) {
            replaceWorkflowSkills(agentId, request.getSkillIds());
        }
        if (request.getMcpServerIds() != null && mcpServerService != null) {
            mcpServerService.replaceBindings(userId, agentId, request.getMcpServerIds());
        }
        return buildDetail(userId, agentId);
    }

    @Transactional
    AgentDeleteData delete(long userId, long agentId) {
        findOwnedAgent(userId, agentId, true);
        LocalDateTime expireAt = LocalDateTime.now().plusDays(TRASH_GRACE_DAYS);
        agentMapper.update(null, Wrappers.<Agent>lambdaUpdate()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .set(Agent::getIsDeleted, true)
                .set(Agent::getExpireAt, expireAt)
                .set(Agent::getStatus, STATUS_IDLE));
        return new AgentDeleteData(expireAt);
    }

    PageResult<TrashAgentItem> listTrash(long userId, int page, int size) {
        int p = normalizePage(page);
        int s = normalizeSize(size);
        LambdaQueryWrapper<Agent> wrapper = Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, true);
        long total = agentMapper.selectCount(wrapper);
        wrapper.orderByAsc(Agent::getExpireAt);
        List<TrashAgentItem> records = agentMapper.selectList(wrapper.last(buildLimitSql(p, s)))
                .stream().map(this::toTrashItem).toList();
        return PageResult.of(records, total, p, s);
    }

    @Transactional
    AgentRestoreData restore(long userId, long agentId) {
        Agent agent = agentMapper.selectOne(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, true)
                .last("LIMIT 1"));
        if (agent == null) {
            throw new BusinessException(ResultCode.AGENT_NOT_FOUND);
        }
        agentMapper.update(null, Wrappers.<Agent>lambdaUpdate()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .set(Agent::getIsDeleted, false)
                .set(Agent::getExpireAt, null));
        return new AgentRestoreData(agent.getId(), agent.getName(), agent.getStatus(), false, null);
    }

    @Transactional
    AgentActionData start(long userId, long agentId) {
        Agent agent = findOwnedAgent(userId, agentId, true);
        Model model = requireDispatchModel(userId, agent);
        ApiKey apiKey = loadOwnedApiKey(userId, model != null ? model.getApiKeyId() : agent.getApiKeyId());
        if (apiKey == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "Agent 绑定的 API Key 不存在或不属于当前用户");
        }
        String plainKey;
        try {
            plainKey = aesUtils.decrypt(apiKey.getEncryptedKey());
        } catch (BusinessException e) {
            log.warn("Agent 启动解密 API Key 失败 agentId={} keyId={} keyFp={}（对外消息不变）",
                    agentId, apiKey.getId(), aesUtils.keyFingerprint());
            throw e;
        }
        AgentConfigPayload config = agentConfigAssembler.assemble(agent, apiKey, model);
        pythonInternalClient.startAgent(agentId, new AgentStartPayload(userId, config, plainKey));

        agentMapper.update(null, Wrappers.<Agent>lambdaUpdate()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .set(Agent::getStatus, STATUS_RUNNING)
                .set(Agent::getLastRunAt, LocalDateTime.now()));
        return new AgentActionData(agentId, STATUS_RUNNING, "已下发启动指令");
    }

    @Transactional
    AgentActionData stop(long userId, long agentId) {
        findOwnedAgent(userId, agentId, true);
        pythonInternalClient.stopAgent(agentId);
        agentMapper.update(null, Wrappers.<Agent>lambdaUpdate()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .set(Agent::getStatus, STATUS_IDLE));
        return new AgentActionData(agentId, STATUS_IDLE, "已下发停止指令");
    }

    AgentStatusData status(long userId) {
        List<Agent> agents = agentMapper.selectList(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false));
        List<AgentRealtimeStatus> list = new ArrayList<>();
        for (Agent agent : agents) {
            String key = REDIS_STATUS_KEY_PREFIX + userId + ":" + agent.getId();
            Map<String, String> hash = redisTemplate.<String, String>opsForHash().entries(key);
            if (hash == null || hash.isEmpty()) {
                continue;
            }
            AgentRealtimeStatus realtime = new AgentRealtimeStatus();
            realtime.setAgentId(agent.getId());
            realtime.setName(hash.getOrDefault("agent_name", agent.getName()));
            if (isStatusHeartbeatStale(hash.get("updated_at"))) {
                // R-10：超过阈值（或 updated_at 缺失/不可解析）视为心跳已断，
                // 对外回落 idle；任务/进度/文案属于过期上下文，一并清空，避免「永久执行中」。
                realtime.setStatus(STATUS_IDLE);
            } else {
                realtime.setStatus(hash.get("status"));
                realtime.setTaskId(parseLong(hash.get("task_id")));
                realtime.setProgress(parseInt(hash.get("progress")));
                realtime.setMessage(hash.get("message"));
            }
            list.add(realtime);
        }
        return new AgentStatusData(list);
    }

    /**
     * 判断 Redis 状态心跳是否过期（R-10 读取兜底，只读不写）。
     *
     * <p>{@code updated_at} 由 Python 以 UTC ISO-8601 写入（如 {@code 2026-11-28T12:34:56.789Z}）。
     * 缺失或不可解析时视为「无法证明新鲜」，按过期处理（fail-safe：宁可显示 idle，
     * 也不把被杀进程的残留 running 永久展示给用户）。</p>
     */
    private boolean isStatusHeartbeatStale(String updatedAt) {
        Instant heartbeat = parseIsoInstant(updatedAt);
        if (heartbeat == null) {
            return true;
        }
        int seconds = Math.max(1, statusStaleSeconds);
        return heartbeat.isBefore(Instant.now().minusSeconds(seconds));
    }

    /** 解析契约里的 UTC ISO-8601 时间串；无时区的历史值按 UTC 解释；非法返回 {@code null}。 */
    private Instant parseIsoInstant(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        String text = value.trim();
        try {
            return OffsetDateTime.parse(text).toInstant();
        } catch (DateTimeParseException ignored) {
            // 继续尝试无时区格式
        }
        try {
            return LocalDateTime.parse(text).toInstant(ZoneOffset.UTC);
        } catch (DateTimeParseException ignored) {
            return null;
        }
    }

    /**
     * 按信息类型/能力标签筛选候选 Agent（显式 userId，便于单测）。
     *
     * <p>实现要点：</p>
     * <ul>
     *   <li>仅取当前用户、未软删的 Agent；</li>
     *   <li>SQL 只投影候选筛选所需列，<b>不</b>读 {@code system_prompt} / {@code capability_contract}，
     *       避免每次通信读全量角色提示词（任务书 M1-A 已知陷阱②）；</li>
     *   <li>JSON 数组列的匹配在内存中以「精确整词」完成（简单内存过滤，不引 JSON 解析器）。</li>
     * </ul>
     */
    List<AgentCandidate> findCandidates(long userId, String infoType, String capabilityTag) {
        LambdaQueryWrapper<Agent> wrapper = Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getUserId, userId)
                .eq(Agent::getIsDeleted, false)
                .select(Agent::getId, Agent::getName, Agent::getRoleDescription, Agent::getStatus,
                        Agent::getWorkspaceId, Agent::getCapabilityTags, Agent::getInfoTypes,
                        Agent::getCommPermissions)
                .orderByDesc(Agent::getCreatedAt);
        List<AgentCandidate> candidates = new ArrayList<>();
        for (Agent agent : agentMapper.selectList(wrapper)) {
            if (!containsValue(parseStringArray(agent.getInfoTypes()), infoType)) {
                continue;
            }
            if (!containsValue(parseStringArray(agent.getCapabilityTags()), capabilityTag)) {
                continue;
            }
            candidates.add(toCandidate(agent));
        }
        return candidates;
    }

    /** 候选筛选匹配：空过滤值视为「该维度不过滤」；否则要求精确整词命中。 */
    private boolean containsValue(List<String> values, String value) {
        if (value == null || value.isBlank()) {
            return true;
        }
        return values != null && values.contains(value.trim());
    }

    private AgentCandidate toCandidate(Agent agent) {
        AgentCandidate candidate = new AgentCandidate();
        candidate.setId(agent.getId());
        candidate.setName(agent.getName());
        candidate.setRoleDescription(agent.getRoleDescription());
        candidate.setStatus(agent.getStatus());
        candidate.setWorkspaceId(agent.getWorkspaceId());
        candidate.setCapabilityTags(parseStringArray(agent.getCapabilityTags()));
        candidate.setInfoTypes(parseStringArray(agent.getInfoTypes()));
        candidate.setCommPermissions(parseObject(agent.getCommPermissions()));
        return candidate;
    }

    /** 序列化任意对象为 JSON 文本（{@code null} 返回 {@code null}）；失败抛 40001（不静默吞错）。 */
    private String serializeJson(Object value) {
        if (value == null) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(value);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "能力元数据序列化失败");
        }
    }

    /** 解析 JSON 对象字符串（空值或解析失败返回 {@code null}，不伪造）。 */
    private Map<String, Object> parseObject(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            return objectMapper.readValue(json, Map.class);
        } catch (RuntimeException e) {
            return null;
        }
    }

    /** 解析 JSON 字符串数组（空值或解析失败返回 {@code null}，不伪造）。 */
    private List<String> parseStringArray(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            String[] array = objectMapper.readValue(json, String[].class);
            return List.of(array);
        } catch (RuntimeException e) {
            return null;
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

    private Agent findOwnedAgent(long userId, long agentId, boolean mustActive) {
        LambdaQueryWrapper<Agent> wrapper = Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId);
        if (mustActive) {
            wrapper.eq(Agent::getIsDeleted, false);
        }
        wrapper.last("LIMIT 1");
        Agent agent = agentMapper.selectOne(wrapper);
        if (agent == null) {
            throw new BusinessException(ResultCode.AGENT_NOT_FOUND);
        }
        return agent;
    }

    private ApiKey loadOwnedApiKey(long userId, Long apiKeyId) {
        if (apiKeyId == null) {
            return null;
        }
        return apiKeyMapper.selectOne(Wrappers.<ApiKey>lambdaQuery()
                .eq(ApiKey::getId, apiKeyId)
                .eq(ApiKey::getUserId, userId)
                .last("LIMIT 1"));
    }

    private void ensureApiKeyOwned(long userId, Long apiKeyId) {
        if (loadOwnedApiKey(userId, apiKeyId) == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "API Key 不存在或不属于当前用户");
        }
    }

    /** 读取当前用户名下的模型；不存在返回 {@code null}（不抛错，供派发区分「无绑定」与「被删」）。 */
    private Model loadOwnedModel(long userId, Long modelId) {
        if (modelId == null) {
            return null;
        }
        return modelMapper.selectOne(Wrappers.<Model>lambdaQuery()
                .eq(Model::getId, modelId)
                .eq(Model::getUserId, userId)
                .last("LIMIT 1"));
    }

    /** 创建/更新 Agent 选模型：必须归属当前用户且处于启用态。 */
    private Model requireActiveOwnedModel(long userId, Long modelId) {
        Model model = loadOwnedModel(userId, modelId);
        if (model == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "模型不存在或不属于当前用户");
        }
        if (!Boolean.TRUE.equals(model.getIsActive())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "模型已停用，请先在设置中启用");
        }
        return model;
    }

    /**
     * 派发/启动前解析 Agent 绑定的模型。
     *
     * <p>{@code model_id} 为空 = 旧口径（全局默认），返回 {@code null} 不阻断；
     * 有绑定但模型被删/停用则显式拒绝，避免静默回落到全局模型造成「假切换」。</p>
     */
    private Model requireDispatchModel(long userId, Agent agent) {
        return AgentModelResolver.resolveForDispatch(modelMapper, userId, agent);
    }

    private void ensureNameAvailable(long userId, String name, Long excludeAgentId) {
        LambdaQueryWrapper<Agent> wrapper = Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getUserId, userId)
                .eq(Agent::getName, name)
                .eq(Agent::getIsDeleted, false);
        if (excludeAgentId != null) {
            wrapper.ne(Agent::getId, excludeAgentId);
        }
        if (agentMapper.selectCount(wrapper) > 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "Agent 名称已存在");
        }
    }

    /**
     * 解析创建 Agent 时要绑定的工作区 ID。
     *
     * <p>显式传入 {@code requestedWorkspaceId} 时校验其存在且属于当前用户（否则 404）；
     * 缺省（{@code null}）时取用户默认工作区，不存在则自动创建。</p>
     *
     * <p>隔离说明：不同工作区的 Agent 之间禁止通信，本方法确保 Agent 一定有工作区归属。</p>
     */
    private Long resolveWorkspaceId(long userId, Long requestedWorkspaceId) {
        if (requestedWorkspaceId != null) {
            return workspaceService.requireOwnedWorkspaceId(userId, requestedWorkspaceId);
        }
        return workspaceService.getOrCreateDefaultWorkspaceId(userId);
    }

    /**
     * 替换 Agent 工具绑定。
     *
     * <p>{@code toolIds == null} = 创建时未指定 → 默认绑定全部启用工具；
     * 显式空数组 = 用户主动取消全部（保留最小权限能力）。</p>
     */
    /**
     * 替换 Agent 工具绑定。
     *
     * <p>{@code toolIds == null} = 创建时未指定 → 默认绑定全部启用工具；
     * 显式空数组 = 用户主动取消全部（保留最小权限能力）。</p>
     */
    private void replaceTools(long agentId, List<Long> toolIds) {
        agentSkillMapper.delete(Wrappers.<AgentSkill>lambdaQuery().eq(AgentSkill::getAgentId, agentId));
        List<Long> effective = toolIds;
        if (effective == null) {
            if (toolCatalogMapper == null) {
                return;
            }
            effective = toolCatalogMapper.selectList(Wrappers.<Skill>lambdaQuery()
                            .eq(Skill::getIsActive, true))
                    .stream().map(Skill::getId).toList();
        }
        for (Long toolId : new LinkedHashSet<>(effective)) {
            if (toolId == null) continue;
            AgentSkill relation = new AgentSkill();
            relation.setAgentId(agentId);
            relation.setSkillId(toolId);
            agentSkillMapper.insert(relation);
        }
    }

    /** 替换 Agent 工作流技能绑定。 */
    private void replaceWorkflowSkills(long agentId, List<Long> skillIds) {
        if (agentWorkflowSkillMapper == null) {
            return;
        }
        agentWorkflowSkillMapper.delete(Wrappers.<AgentWorkflowSkill>lambdaQuery()
                .eq(AgentWorkflowSkill::getAgentId, agentId));
        if (skillIds == null) {
            return;
        }
        for (Long skillId : new LinkedHashSet<>(skillIds)) {
            if (skillId == null) continue;
            AgentWorkflowSkill relation = new AgentWorkflowSkill();
            relation.setAgentId(agentId);
            relation.setSkillId(skillId);
            agentWorkflowSkillMapper.insert(relation);
        }
    }

    private AgentDetail buildDetail(long userId, long agentId) {
        Agent agent = findOwnedAgent(userId, agentId, false);
        AgentDetail detail = new AgentDetail();
        detail.setId(agent.getId());
        detail.setName(agent.getName());
        detail.setRoleDescription(agent.getRoleDescription());
        detail.setSystemPrompt(agent.getSystemPrompt());
        detail.setApiKeyId(agent.getApiKeyId());
        detail.setModelId(agent.getModelId());
        detail.setModelName(agent.getModelName());
        detail.setMaxTurns(agent.getMaxTurns());
        detail.setMaxContextTokens(agent.getMaxContextTokens());
        detail.setThinkingLevel(agent.getThinkingLevel());
        detail.setAvatarType(agent.getAvatarType());
        detail.setAvatarColor(agent.getAvatarColor());
        detail.setMemoryEnabled(agent.getMemoryEnabled());
        detail.setTemperature(agent.getTemperature());
        detail.setWorkspacePath(agent.getWorkspacePath());
        detail.setStatus(agent.getStatus());
        detail.setLastRunAt(agent.getLastRunAt());
        detail.setIsDeleted(agent.getIsDeleted());
        detail.setExpireAt(agent.getExpireAt());
        detail.setCreatedAt(agent.getCreatedAt());
        detail.setTools(agentConfigAssembler.loadToolRefs(agentId));
        detail.setSkills(agentConfigAssembler.loadSkillRefs(agentId));
        detail.setMcpServerIds(mcpServerService == null
                ? List.of()
                : mcpServerService.listBoundServerIds(agentId));
        detail.setWorkspaceId(agent.getWorkspaceId());
        detail.setCapabilityContract(parseObject(agent.getCapabilityContract()));
        detail.setCapabilityTags(parseStringArray(agent.getCapabilityTags()));
        detail.setInfoTypes(parseStringArray(agent.getInfoTypes()));
        detail.setCommPermissions(parseObject(agent.getCommPermissions()));
        detail.setTaskCount(taskMapper.selectCount(
                Wrappers.<Task>lambdaQuery().eq(Task::getAgentId, agentId)));
        ApiKey apiKey = loadOwnedApiKey(userId, agent.getApiKeyId());
        if (apiKey != null) {
            detail.setApiKeyAlias(apiKey.getAlias());
            detail.setApiKeyMask(apiKey.getKeyMask());
        }
        return detail;
    }

    private AgentListItem toListItem(Agent agent) {
        AgentListItem item = new AgentListItem();
        item.setId(agent.getId());
        item.setName(agent.getName());
        item.setRoleDescription(agent.getRoleDescription());
        item.setStatus(agent.getStatus());
        item.setLastRunAt(agent.getLastRunAt());
        item.setIsDeleted(agent.getIsDeleted());
        item.setMemoryEnabled(agent.getMemoryEnabled());
        item.setMaxContextTokens(agent.getMaxContextTokens());
        item.setAvatarType(agent.getAvatarType());
        item.setAvatarColor(agent.getAvatarColor());
        item.setCreatedAt(agent.getCreatedAt());
        return item;
    }

    private TrashAgentItem toTrashItem(Agent agent) {
        TrashAgentItem item = new TrashAgentItem();
        item.setId(agent.getId());
        item.setName(agent.getName());
        item.setRoleDescription(agent.getRoleDescription());
        item.setStatus(agent.getStatus());
        item.setLastRunAt(agent.getLastRunAt());
        item.setIsDeleted(agent.getIsDeleted());
        item.setMemoryEnabled(agent.getMemoryEnabled());
        item.setMaxContextTokens(agent.getMaxContextTokens());
        item.setAvatarType(agent.getAvatarType());
        item.setAvatarColor(agent.getAvatarColor());
        item.setCreatedAt(agent.getCreatedAt());
        item.setExpireAt(agent.getExpireAt());
        return item;
    }

    /** 0=清除；null=不设；其余钳制到 4000..2,000,000。 */
    private Integer normalizeMaxContextTokens(Integer value) {
        if (value == null || value == 0) {
            return null;
        }
        if (value < 4_000 || value > 2_000_000) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "上下文预算需为 0（清除）或 4000–2000000");
        }
        return value;
    }

    /** 思考档位合法值；非法一律 40001。 */
    private static final java.util.Set<String> THINKING_LEVELS =
            java.util.Set.of("off", "low", "medium", "high", "xhigh");

    private String requireThinkingLevel(String value) {
        if (!THINKING_LEVELS.contains(value)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "思考档位只能是 off/low/medium/high/xhigh");
        }
        return value;
    }

    /** 空串=清除（回退稳定派生/体型自带色）；null=不设。 */
    private String normalizeOptionalText(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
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

    /**
     * 手工分页 SQL。
     *
     * <p>说明：MyBatis-Plus 3.5.17 起 {@code PaginationInnerInterceptor} 迁至独立的
     * {@code mybatis-plus-jsqlparser} 模块，而本项目 pom 未引入（且 T4 不可改 pom），
     * 故不用 {@code selectPage}，改由 count + LIMIT/OFFSET 手工分页（分页参数已归一化，
     * 不拼接外部输入）。</p>
     */
    private String buildLimitSql(int page, int size) {
        long offset = (long) (page - 1) * size;
        return "LIMIT " + size + " OFFSET " + offset;
    }

    private Long parseLong(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        try {
            return Long.valueOf(value.trim());
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private Integer parseInt(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        try {
            return Integer.valueOf(value.trim());
        } catch (NumberFormatException e) {
            return null;
        }
    }
}
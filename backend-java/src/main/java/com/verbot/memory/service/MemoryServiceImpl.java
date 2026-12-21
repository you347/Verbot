package com.verbot.memory.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.MemorySearchData;
import com.verbot.agent.client.dto.MemorySearchPayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.memory.dto.request.GlobalMemoryCreateRequest;
import com.verbot.memory.dto.request.GlobalMemoryUpdateRequest;
import com.verbot.memory.dto.response.AgentPrivateMemoryItem;
import com.verbot.memory.dto.response.GlobalMemoryItem;
import com.verbot.memory.dto.response.MemoryDeleteData;
import com.verbot.memory.dto.response.MemoryReindexData;
import com.verbot.memory.dto.response.MemorySemanticItem;
import com.verbot.memory.dto.response.MemorySemanticSearchData;
import com.verbot.memory.entity.AgentMemory;
import com.verbot.memory.mapper.AgentMemoryMapper;
import com.verbot.memory.repository.GlobalMemoryAuthorityRepository;
import com.verbot.memory.repository.GlobalMemoryState;
import com.verbot.learning.service.LearningFeedbackService;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
/**
 * 记忆服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：全局记忆与私有记忆的一切查询/写入强制带 {@code user_id}；
 *       私有记忆查询前先校验 {@code agent_id} 归属当前用户（不属于即 40402）；</li>
 *   <li>边界：{@code agent_memories} 写入归 Python，本实现<b>只读 + 软删</b>，不含任何新增/更新私有记忆的路径；</li>
 *   <li>软删除：仅置 {@code is_deleted=1}，不物理删除；</li>
 *   <li>分页：手工 {@code LIMIT/OFFSET}（与 agent/task 模块一致）。</li>
 * </ul>
 */
@Service
public class MemoryServiceImpl implements MemoryService {

    /** 全局记忆来源：用户手动添加。 */
    private static final String SOURCE_MANUAL = "manual";

    /** 审核状态：AI 抽取待审核。 */
    private static final String REVIEW_PENDING = "pending";

    /** 审核状态：已通过（历史行迁移默认值）。 */
    private static final String REVIEW_APPROVED = "approved";

    /** 审核状态：已拒绝。 */
    private static final String REVIEW_REJECTED = "rejected";

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 100;

    /** 语义检索范围：共享长期。 */
    private static final String SCOPE_GLOBAL = "global";

    /** 语义检索范围：Agent 私有长期。 */
    private static final String SCOPE_AGENT = "agent";

    /** 语义检索返回条数上限（与契约一致）。 */
    private static final int MAX_SEMANTIC_TOP_K = 20;

    /** 全量对账每批条数（01 §4.5：每批 200 入箱）。 */
    private static final int REINDEX_BATCH_SIZE = 200;

    private final GlobalMemoryMapper globalMemoryMapper;

    private final AgentMemoryMapper agentMemoryMapper;

    private final AgentMapper agentMapper;

    private final PythonInternalClient pythonInternalClient;

    /** 共享记忆向量同步箱：生命周期动作与业务写入同一事务入箱（只存坐标）。 */
    private final MemoryVectorSyncOutbox vectorSyncOutbox;

    /** 权威状态只读访问：读取 version / valid_until 供入箱与对账。 */
    private final GlobalMemoryAuthorityRepository authorityRepository;

    /** LA-1 总开关（默认关闭）：关闭时编辑记忆不触碰效用列，保持旧行为。 */
    @org.springframework.beans.factory.annotation.Value(
            "${verbot.learning.feedback-enabled:${LEARNING_FEEDBACK_ENABLED:false}}")
    private boolean learningFeedbackEnabled;

    @org.springframework.beans.factory.annotation.Autowired
    public MemoryServiceImpl(GlobalMemoryMapper globalMemoryMapper,
                             AgentMemoryMapper agentMemoryMapper,
                             AgentMapper agentMapper,
                             PythonInternalClient pythonInternalClient,
                             MemoryVectorSyncOutbox vectorSyncOutbox,
                             GlobalMemoryAuthorityRepository authorityRepository) {
        this.globalMemoryMapper = globalMemoryMapper;
        this.agentMemoryMapper = agentMemoryMapper;
        this.agentMapper = agentMapper;
        this.pythonInternalClient = pythonInternalClient;
        this.vectorSyncOutbox = vectorSyncOutbox;
        this.authorityRepository = authorityRepository;
    }

    /**
     * 兼容既有单元测试的旧构造签名（仅 memory 查询/软删路径使用）。
     *
     * <p>生产环境由 Spring 注入 6 参构造；本构造不被容器使用。缺少同步箱/权威仓库时，
     * 任何会触发入箱或全量对账的方法都会以 NPE 失败，而不是静默跳过同步。</p>
     */
    public MemoryServiceImpl(GlobalMemoryMapper globalMemoryMapper,
                      AgentMemoryMapper agentMemoryMapper,
                      AgentMapper agentMapper,
                      PythonInternalClient pythonInternalClient) {
        this(globalMemoryMapper, agentMemoryMapper, agentMapper, pythonInternalClient, null, null);
    }

    // ---------------------------------------------------------------------
    // 全局长期记忆
    // ---------------------------------------------------------------------

    @Override
    public PageResult<GlobalMemoryItem> listGlobal(String category, int page, int size) {
        long userId = requireLoginUserId();
        int p = page < 1 ? 1 : page;
        int s = size < 1 ? DEFAULT_PAGE_SIZE : Math.min(size, MAX_PAGE_SIZE);

        LambdaQueryWrapper<GlobalMemory> wrapper = Wrappers.<GlobalMemory>lambdaQuery()
                .eq(GlobalMemory::getUserId, userId)
                .eq(GlobalMemory::getIsDeleted, false)
                .eq(GlobalMemory::getReviewStatus, REVIEW_APPROVED);
        if (StringUtils.hasText(category)) {
            wrapper.eq(GlobalMemory::getCategory, category);
        }
        long total = globalMemoryMapper.selectCount(wrapper);
        wrapper.orderByDesc(GlobalMemory::getCreatedAt).orderByDesc(GlobalMemory::getId);
        List<GlobalMemoryItem> records = globalMemoryMapper
                .selectList(wrapper.last("LIMIT " + s + " OFFSET " + (long) (p - 1) * s))
                .stream().map(this::toGlobalItem).toList();
        return PageResult.of(records, total, p, s);
    }

    @Override
    public PageResult<GlobalMemoryItem> listPendingGlobal(int page, int size) {
        long userId = requireLoginUserId();
        int p = page < 1 ? 1 : page;
        int s = size < 1 ? DEFAULT_PAGE_SIZE : Math.min(size, MAX_PAGE_SIZE);

        LambdaQueryWrapper<GlobalMemory> wrapper = Wrappers.<GlobalMemory>lambdaQuery()
                .eq(GlobalMemory::getUserId, userId)
                .eq(GlobalMemory::getIsDeleted, false)
                .eq(GlobalMemory::getReviewStatus, REVIEW_PENDING);
        long total = globalMemoryMapper.selectCount(wrapper);
        wrapper.orderByDesc(GlobalMemory::getCreatedAt).orderByDesc(GlobalMemory::getId);
        List<GlobalMemoryItem> records = globalMemoryMapper
                .selectList(wrapper.last("LIMIT " + s + " OFFSET " + (long) (p - 1) * s))
                .stream().map(this::toGlobalItem).toList();
        return PageResult.of(records, total, p, s);
    }

    @Override
    @Transactional
    public GlobalMemoryItem approveGlobal(long memoryId) {
        long userId = requireLoginUserId();
        GlobalMemory memory = findOwnedGlobal(userId, memoryId);
        String status = effectiveReviewStatus(memory);
        if (REVIEW_APPROVED.equals(status)) {
            // 幂等：重复 approve 不改写审核人与时间，直接返回当前值。
            return toGlobalItem(memory);
        }
        if (!REVIEW_PENDING.equals(status)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "记忆当前状态不接受审核操作");
        }
        LocalDateTime now = LocalDateTime.now();
        int updated = globalMemoryMapper.update(null, Wrappers.<GlobalMemory>lambdaUpdate()
                .eq(GlobalMemory::getId, memoryId)
                .eq(GlobalMemory::getUserId, userId)
                .eq(GlobalMemory::getIsDeleted, false)
                .eq(GlobalMemory::getReviewStatus, REVIEW_PENDING)
                .set(GlobalMemory::getReviewStatus, REVIEW_APPROVED)
                .set(GlobalMemory::getApprovedBy, userId)
                .set(GlobalMemory::getApprovedAt, now)
                .setSql("version = version + 1"));
        if (updated == 0) {
            // 并发下被别人先审：已是目标态则幂等返回，否则按状态冲突拒绝。
            GlobalMemory current = findOwnedGlobal(userId, memoryId);
            if (REVIEW_APPROVED.equals(effectiveReviewStatus(current))) {
                return toGlobalItem(current);
            }
            throw new BusinessException(ResultCode.PARAM_INVALID, "记忆当前状态不接受审核操作");
        }
        vectorSyncOutbox.enqueueCurrentState(userId, memoryId);
        return toGlobalItem(findOwnedGlobal(userId, memoryId));
    }

    @Override
    @Transactional
    public GlobalMemoryItem rejectGlobal(long memoryId) {
        long userId = requireLoginUserId();
        GlobalMemory memory = findOwnedGlobal(userId, memoryId);
        String status = effectiveReviewStatus(memory);
        if (REVIEW_REJECTED.equals(status)) {
            // 幂等：重复 reject 直接返回当前值。
            return toGlobalItem(memory);
        }
        if (!REVIEW_PENDING.equals(status)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "记忆当前状态不接受审核操作");
        }
        int updated = globalMemoryMapper.update(null, Wrappers.<GlobalMemory>lambdaUpdate()
                .eq(GlobalMemory::getId, memoryId)
                .eq(GlobalMemory::getUserId, userId)
                .eq(GlobalMemory::getIsDeleted, false)
                .eq(GlobalMemory::getReviewStatus, REVIEW_PENDING)
                .set(GlobalMemory::getReviewStatus, REVIEW_REJECTED)
                .set(GlobalMemory::getApprovedBy, userId)
                .set(GlobalMemory::getApprovedAt, null)
                .setSql("version = version + 1"));
        if (updated == 0) {
            GlobalMemory current = findOwnedGlobal(userId, memoryId);
            if (REVIEW_REJECTED.equals(effectiveReviewStatus(current))) {
                return toGlobalItem(current);
            }
            throw new BusinessException(ResultCode.PARAM_INVALID, "记忆当前状态不接受审核操作");
        }
        vectorSyncOutbox.enqueueCurrentState(userId, memoryId);
        return toGlobalItem(findOwnedGlobal(userId, memoryId));
    }

    @Override
    @Transactional
    public GlobalMemoryItem createGlobal(GlobalMemoryCreateRequest request) {
        long userId = requireLoginUserId();
        GlobalMemory memory = new GlobalMemory();
        memory.setUserId(userId);
        memory.setCategory(request.getCategory().trim());
        memory.setContent(request.getContent().trim());
        memory.setSource(SOURCE_MANUAL);
        // 用户手动添加默认 approved（R-09）；审核人记为本人，便于审计。
        memory.setReviewStatus(REVIEW_APPROVED);
        memory.setApprovedBy(userId);
        memory.setApprovedAt(LocalDateTime.now());
        memory.setIsDeleted(false);
        globalMemoryMapper.insert(memory);
        vectorSyncOutbox.enqueueCurrentState(userId, memory.getId());
        return toGlobalItem(memory);
    }

    @Override
    @Transactional
    public GlobalMemoryItem updateGlobal(long memoryId, GlobalMemoryUpdateRequest request) {
        long userId = requireLoginUserId();
        GlobalMemory memory = findOwnedGlobal(userId, memoryId);
        String nextContent = request.getContent().trim();
        String nextCategory = StringUtils.hasText(request.getCategory()) ? request.getCategory().trim() : null;
        boolean contentChanged = !nextContent.equals(memory.getContent());
        boolean categoryChanged = nextCategory != null && !nextCategory.equals(memory.getCategory());

        var update = Wrappers.<GlobalMemory>lambdaUpdate()
                .eq(GlobalMemory::getId, memoryId)
                .eq(GlobalMemory::getUserId, userId)
                .eq(GlobalMemory::getIsDeleted, false)
                .set(GlobalMemory::getContent, nextContent)
                .set(StringUtils.hasText(request.getCategory()), GlobalMemory::getCategory, nextCategory);
        if (learningFeedbackEnabled && (contentChanged || categoryChanged)) {
            // LA-1 §5.1 memory_edited：用户编辑既有内容 → 原内容不可靠，降效用并降置信度
            LearningFeedbackService.AppliedUtility applied =
                    LearningFeedbackService.applyMemoryEdited(memory);
            update.set(GlobalMemory::getUtilityScore, applied.utility())
                    .set(GlobalMemory::getContradictCount, applied.contradictCount())
                    .set(GlobalMemory::getVerified, applied.verified())
                    .set(GlobalMemory::getConfidence, applied.confidence());
        }
        update.setSql("version = version + 1");
        globalMemoryMapper.update(null, update);
        vectorSyncOutbox.enqueueCurrentState(userId, memoryId);
        return toGlobalItem(findOwnedGlobal(userId, memoryId));
    }

    @Override
    @Transactional
    public MemoryDeleteData deleteGlobal(long memoryId) {
        long userId = requireLoginUserId();
        findOwnedGlobal(userId, memoryId);
        globalMemoryMapper.update(null, Wrappers.<GlobalMemory>lambdaUpdate()
                .eq(GlobalMemory::getId, memoryId)
                .eq(GlobalMemory::getUserId, userId)
                .eq(GlobalMemory::getIsDeleted, false)
                .set(GlobalMemory::getIsDeleted, true)
                .setSql("version = version + 1"));
        vectorSyncOutbox.enqueueCurrentState(userId, memoryId);
        return new MemoryDeleteData(memoryId, Boolean.TRUE);
    }

    // ---------------------------------------------------------------------
    // Agent 私有记忆（只读 + 软删）
    // ---------------------------------------------------------------------

    @Override
    public PageResult<AgentPrivateMemoryItem> listAgentPrivate(long agentId, int page, int size) {
        long userId = requireLoginUserId();
        ensureAgentOwned(userId, agentId);

        int p = page < 1 ? 1 : page;
        int s = size < 1 ? DEFAULT_PAGE_SIZE : Math.min(size, MAX_PAGE_SIZE);

        LambdaQueryWrapper<AgentMemory> wrapper = Wrappers.<AgentMemory>lambdaQuery()
                .eq(AgentMemory::getUserId, userId)
                .eq(AgentMemory::getAgentId, agentId)
                .eq(AgentMemory::getIsDeleted, false);
        long total = agentMemoryMapper.selectCount(wrapper);
        wrapper.orderByDesc(AgentMemory::getCreatedAt).orderByDesc(AgentMemory::getId);
        List<AgentPrivateMemoryItem> records = agentMemoryMapper
                .selectList(wrapper.last("LIMIT " + s + " OFFSET " + (long) (p - 1) * s))
                .stream().map(this::toAgentPrivateItem).toList();
        return PageResult.of(records, total, p, s);
    }

    @Override
    @Transactional
    public MemoryDeleteData deleteAgentPrivate(long agentId, long memoryId) {
        long userId = requireLoginUserId();
        ensureAgentOwned(userId, agentId);

        AgentMemory memory = agentMemoryMapper.selectOne(Wrappers.<AgentMemory>lambdaQuery()
                .eq(AgentMemory::getId, memoryId)
                .eq(AgentMemory::getAgentId, agentId)
                .eq(AgentMemory::getUserId, userId)
                .eq(AgentMemory::getIsDeleted, false)
                .last("LIMIT 1"));
        if (memory == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "私有记忆不存在");
        }
        agentMemoryMapper.update(null, Wrappers.<AgentMemory>lambdaUpdate()
                .eq(AgentMemory::getId, memoryId)
                .eq(AgentMemory::getAgentId, agentId)
                .eq(AgentMemory::getUserId, userId)
                .set(AgentMemory::getIsDeleted, true));
        return new MemoryDeleteData(memoryId, Boolean.TRUE);
    }

    // ---------------------------------------------------------------------
    // 语义检索（P3 / T38）
    // ---------------------------------------------------------------------

    @Override
    public MemorySemanticSearchData semanticSearch(String query, String scope, Long agentId, int topK) {
        long userId = requireLoginUserId();
        String text = query == null ? "" : query.trim();
        if (!StringUtils.hasText(text)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "语义检索需要非空查询文本");
        }
        String normalizedScope = StringUtils.hasText(scope) ? scope.trim().toLowerCase() : SCOPE_GLOBAL;
        if (!SCOPE_GLOBAL.equals(normalizedScope) && !SCOPE_AGENT.equals(normalizedScope)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "scope 只能是 global 或 agent");
        }
        if (topK < 1 || topK > MAX_SEMANTIC_TOP_K) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "top_k 必须在 1-" + MAX_SEMANTIC_TOP_K + " 之间");
        }
        if (SCOPE_AGENT.equals(normalizedScope)) {
            if (agentId == null) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "scope=agent 时必须提供 agent_id");
            }
            ensureAgentOwned(userId, agentId);
        }

        MemorySearchData raw = pythonInternalClient.searchMemories(
                new MemorySearchPayload(userId, normalizedScope, agentId, text, topK));

        List<MemorySemanticItem> items = new ArrayList<>();
        if (raw.getItems() != null) {
            for (MemorySearchData.Item hit : raw.getItems()) {
                MemorySemanticItem item = SCOPE_AGENT.equals(normalizedScope)
                        ? findAgentSemanticItem(userId, agentId, hit)
                        : findGlobalSemanticItem(userId, hit);
                if (item != null) {
                    items.add(item);
                }
            }
        }
        return new MemorySemanticSearchData(text, normalizedScope, items);
    }

    /** 共享长期命中：以本库当前值为准，已删 / 不属于当前用户则跳过。 */
    private MemorySemanticItem findGlobalSemanticItem(long userId, MemorySearchData.Item hit) {
        GlobalMemory memory = globalMemoryMapper.selectOne(Wrappers.<GlobalMemory>lambdaQuery()
                .eq(GlobalMemory::getId, hit.getMemoryId())
                .eq(GlobalMemory::getUserId, userId)
                .eq(GlobalMemory::getIsDeleted, false)
                .eq(GlobalMemory::getReviewStatus, REVIEW_APPROVED)
                .last("LIMIT 1"));
        if (memory == null) {
            return null;
        }
        MemorySemanticItem item = new MemorySemanticItem();
        item.setId(memory.getId());
        item.setAgentId(null);
        item.setCategory(memory.getCategory());
        item.setContent(memory.getContent());
        item.setSource(memory.getSource());
        item.setCreatedAt(memory.getCreatedAt());
        item.setDistance(hit.getDistance());
        return item;
    }

    /** 私有长期命中：同样以本库当前值为准，且强制 agent_id + user_id 归属。 */
    private MemorySemanticItem findAgentSemanticItem(long userId, long agentId, MemorySearchData.Item hit) {
        AgentMemory memory = agentMemoryMapper.selectOne(Wrappers.<AgentMemory>lambdaQuery()
                .eq(AgentMemory::getId, hit.getMemoryId())
                .eq(AgentMemory::getAgentId, agentId)
                .eq(AgentMemory::getUserId, userId)
                .eq(AgentMemory::getIsDeleted, false)
                .last("LIMIT 1"));
        if (memory == null) {
            return null;
        }
        MemorySemanticItem item = new MemorySemanticItem();
        item.setId(memory.getId());
        item.setAgentId(memory.getAgentId());
        item.setCategory(memory.getCategory());
        item.setContent(memory.getContent());
        item.setSource(memory.getSource());
        item.setCreatedAt(memory.getCreatedAt());
        item.setDistance(hit.getDistance());
        return item;
    }

    // ---------------------------------------------------------------------
    // 全局长期记忆索引重建（W3-A）
    // ---------------------------------------------------------------------

    @Override
    public MemoryReindexData reindexGlobal() {
        long userId = requireLoginUserId();
        long total = authorityRepository.countAll(userId);
        if (total <= 0) {
            return new MemoryReindexData(0, 0, 0, 0, 0, 0);
        }

        long upserted = 0;
        long deleted = 0;
        long offset = 0;
        while (offset < total) {
            List<GlobalMemoryState> batch = authorityRepository.scanForReconcile(
                    userId, REINDEX_BATCH_SIZE, offset);
            if (batch.isEmpty()) {
                break;
            }
            LocalDateTime now = authorityRepository.now();
            for (GlobalMemoryState state : batch) {
                if (state.isVisible(now)) {
                    vectorSyncOutbox.enqueue(userId, state.id(), "upsert", state.version());
                    upserted++;
                } else {
                    // pending / rejected / deleted / 过期：入箱 delete，修复历史残留向量。
                    vectorSyncOutbox.enqueue(userId, state.id(), "delete", state.version());
                    deleted++;
                }
            }
            offset += batch.size();
        }
        // 契约字段：enqueued=upsert+delete；upsert/delete 为真实动作；
        // total/indexed/skipped 保留为兼容别名（indexed=upsert，skipped=delete）。
        return new MemoryReindexData(
                total, upserted, deleted, upserted + deleted, upserted, deleted);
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

    private void ensureAgentOwned(long userId, long agentId) {
        long owned = agentMapper.selectCount(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId));
        if (owned == 0) {
            throw new BusinessException(ResultCode.AGENT_NOT_FOUND);
        }
    }

    private GlobalMemory findOwnedGlobal(long userId, long memoryId) {
        GlobalMemory memory = globalMemoryMapper.selectOne(Wrappers.<GlobalMemory>lambdaQuery()
                .eq(GlobalMemory::getId, memoryId)
                .eq(GlobalMemory::getUserId, userId)
                .eq(GlobalMemory::getIsDeleted, false)
                .last("LIMIT 1"));
        if (memory == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "记忆不存在");
        }
        return memory;
    }

    private GlobalMemoryItem toGlobalItem(GlobalMemory memory) {
        GlobalMemoryItem item = new GlobalMemoryItem();
        item.setId(memory.getId());
        item.setCategory(memory.getCategory());
        item.setContent(memory.getContent());
        item.setSource(memory.getSource());
        item.setReviewStatus(effectiveReviewStatus(memory));
        item.setCreatedAt(memory.getCreatedAt());
        item.setUtilityScore(memory.getUtilityScore() == null
                ? new java.math.BigDecimal("0.500") : memory.getUtilityScore());
        item.setUseCount(memory.getUseCount() == null ? 0 : memory.getUseCount());
        item.setVerified(Boolean.TRUE.equals(memory.getVerified()));
        item.setConfidence(memory.getConfidence() == null ? "medium" : memory.getConfidence());
        return item;
    }

    /**
     * 生效审核状态：NULL 视为 approved（R-09 迁移前的旧行由 NOT NULL DEFAULT 覆盖；
     * 此处兜底仅用于防御性兼容，不伪造 pending / rejected）。
     */
    private String effectiveReviewStatus(GlobalMemory memory) {
        String status = memory.getReviewStatus();
        return StringUtils.hasText(status) ? status : REVIEW_APPROVED;
    }

    private AgentPrivateMemoryItem toAgentPrivateItem(AgentMemory memory) {
        AgentPrivateMemoryItem item = new AgentPrivateMemoryItem();
        item.setId(memory.getId());
        item.setAgentId(memory.getAgentId());
        item.setCategory(memory.getCategory());
        item.setContent(memory.getContent());
        item.setSource(memory.getSource());
        item.setExpiryType(memory.getExpiryType());
        item.setCreatedAt(memory.getCreatedAt());
        item.setUtilityScore(memory.getUtilityScore() == null
                ? new java.math.BigDecimal("0.500") : memory.getUtilityScore());
        item.setUseCount(memory.getUseCount() == null ? 0 : memory.getUseCount());
        item.setVerified(Boolean.TRUE.equals(memory.getVerified()));
        item.setConfidence(memory.getConfidence() == null ? "medium" : memory.getConfidence());
        return item;
    }
}

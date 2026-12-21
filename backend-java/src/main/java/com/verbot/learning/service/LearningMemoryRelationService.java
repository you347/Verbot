package com.verbot.learning.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.CallbackMemoryRelationItem;
import com.verbot.learning.dto.CallbackMemoryRelationSeed;
import com.verbot.learning.dto.CallbackMemoryRelationsExpandRequest;
import com.verbot.learning.dto.CallbackMemoryRelationsRequest;
import com.verbot.learning.dto.MemoryRelationCandidate;
import com.verbot.learning.dto.MemoryRelationsData;
import com.verbot.learning.dto.MemoryRelationsExpandData;
import com.verbot.learning.repository.MemoryRelationRepository;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * LA-13 可选图谱：Reflect relations 写入与召回 1 跳扩展。
 *
 * <p>写权边界：{@code memory_relations} 仅 Java 写/读；Python Reflect 经
 * {@code POST /api/v1/callback/learning/memory-relations} 写入，混合检索经
 * {@code .../memory-relations/expand} 取第 3 路候选，不直连关系表。</p>
 *
 * <p>默认关闭（{@code verbot.learning.memory-relations-enabled=false}）：关闭时
 * 零 DB 写入、expand 返回 disabled 与空候选。开启后也只做 1 跳实体匹配，
 * 不建图数据库、不做多跳推理。</p>
 */
@Service
public class LearningMemoryRelationService {

    private static final Logger log = LoggerFactory.getLogger(LearningMemoryRelationService.class);

    public static final Set<String> MEMORY_TYPES = Set.of("agent_memory", "global_memory");

    private static final int MAX_RELATIONS = 10;
    private static final int MAX_SEEDS = 40;
    private static final int MAX_SUBJECT_CHARS = 120;
    private static final int MAX_RELATION_CHARS = 60;
    private static final int MAX_OBJECT_CHARS = 120;
    private static final int MAX_ENTITIES = 10;
    private static final int DEFAULT_TOP_K = 20;

    private final TaskMapper taskMapper;
    private final MemoryRelationRepository repository;

    @Value("${verbot.learning.memory-relations-enabled:${MEMORY_RELATIONS_ENABLED:false}}")
    private boolean relationsEnabled = false;

    @Value("${verbot.learning.memory-relations-top-k:${MEMORY_RELATIONS_TOP_K:20}}")
    private int maxTopK = DEFAULT_TOP_K;

    public LearningMemoryRelationService(TaskMapper taskMapper, MemoryRelationRepository repository) {
        this.taskMapper = taskMapper;
        this.repository = repository;
    }

    /**
     * 处理 Reflect relations 回调：校验归属/长度/来源记忆可见性后幂等写入。
     */
    public MemoryRelationsData handleRelations(CallbackMemoryRelationsRequest request) {
        if (request == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请求体不能为空");
        }
        List<CallbackMemoryRelationItem> items = request.getRelations();
        int total = items == null ? 0 : items.size();
        if (!relationsEnabled) {
            return new MemoryRelationsData(0, total, true, "relations_disabled");
        }
        if (items == null || items.isEmpty() || total > MAX_RELATIONS) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "relations 数量必须在 1-" + MAX_RELATIONS + " 之间");
        }
        Long taskId = request.getTaskId();
        Long userId = request.getUserId();
        Long agentId = request.getAgentId();
        if (taskId == null || taskId <= 0 || userId == null || userId <= 0
                || agentId == null || agentId <= 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "task_id/user_id/agent_id 非法");
        }
        String runId = trimToNull(request.getRunId());
        if (runId != null && runId.length() > 36) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "run_id 超过 36 字符");
        }
        Task task = taskMapper.selectById(taskId);
        if (task == null || (task.getIsDeleted() != null && task.getIsDeleted() != 0)) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务不存在");
        }
        if (!userId.equals(task.getUserId())) {
            throw new BusinessException(ResultCode.FORBIDDEN, "任务归属不一致");
        }
        if (task.getAgentId() != null && !agentId.equals(task.getAgentId())) {
            throw new BusinessException(ResultCode.FORBIDDEN, "Agent 与任务归属不一致");
        }

        int applied = 0;
        int skipped = 0;
        for (CallbackMemoryRelationItem item : items) {
            if (persistItem(userId, agentId, item)) {
                applied++;
            } else {
                skipped++;
            }
        }
        log.info("Reflect relations 写入完成：task_id={} applied={} skipped={}", taskId, applied, skipped);
        return new MemoryRelationsData(applied, skipped, false, "ok");
    }

    private boolean persistItem(long userId, long agentId, CallbackMemoryRelationItem item) {
        if (item == null) {
            return false;
        }
        String subject = limit(trimToNull(item.getSubject()), MAX_SUBJECT_CHARS);
        String relation = limit(trimToNull(item.getRelation()), MAX_RELATION_CHARS);
        String object = limit(trimToNull(item.getObject()), MAX_OBJECT_CHARS);
        if (subject == null || relation == null || object == null) {
            return false;
        }
        String sourceType = trimToNull(item.getSourceMemoryType());
        if (sourceType == null || !MEMORY_TYPES.contains(sourceType)) {
            return false;
        }
        Long sourceId = item.getSourceMemoryId();
        if (sourceId == null || sourceId <= 0) {
            return false;
        }
        Double rawConfidence = item.getConfidence();
        if (rawConfidence == null || rawConfidence.isNaN() || rawConfidence < 0.0 || rawConfidence > 1.0) {
            return false;
        }
        // 来源记忆必须真实存在且归属当前用户（私有还须属于该 Agent；共享须已审核）
        boolean visible = "agent_memory".equals(sourceType)
                ? repository.existsAgentMemory(userId, agentId, sourceId)
                : repository.existsGlobalMemory(userId, sourceId);
        if (!visible) {
            return false;
        }
        BigDecimal confidence = BigDecimal.valueOf(rawConfidence).setScale(3, RoundingMode.HALF_UP);
        return repository.insertIgnore(userId, agentId, subject, relation, object,
                sourceType, sourceId, confidence) > 0;
    }

    /**
     * 1 跳扩展：种子记忆 → 关系实体词 → 目标记忆表 LOCATE 匹配 → 按实体权重评分。
     */
    public MemoryRelationsExpandData expand(CallbackMemoryRelationsExpandRequest request) {
        if (request == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请求体不能为空");
        }
        if (!relationsEnabled) {
            return new MemoryRelationsExpandData(List.of(), true, "relations_disabled");
        }
        Long userId = request.getUserId();
        Long agentId = request.getAgentId();
        if (userId == null || userId <= 0 || agentId == null || agentId <= 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "user_id/agent_id 非法");
        }
        List<CallbackMemoryRelationSeed> seeds = request.getSeeds();
        if (seeds == null || seeds.isEmpty() || seeds.size() > MAX_SEEDS) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "seeds 数量必须在 1-" + MAX_SEEDS + " 之间");
        }
        String filter = trimToNull(request.getMemoryTypeFilter());
        if (filter != null && !MEMORY_TYPES.contains(filter)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "memory_type_filter 非法");
        }
        int topK = request.getTopK() == null ? DEFAULT_TOP_K : request.getTopK();
        int maxTop = maxTopK <= 0 ? DEFAULT_TOP_K : Math.min(maxTopK, 50);
        topK = Math.max(1, Math.min(topK, maxTop));

        Map<String, List<Long>> seedIdsByType = new LinkedHashMap<>();
        for (CallbackMemoryRelationSeed seed : seeds) {
            if (seed == null) {
                continue;
            }
            String type = trimToNull(seed.getMemoryType());
            Long memoryId = seed.getMemoryId();
            if (type == null || !MEMORY_TYPES.contains(type) || memoryId == null || memoryId <= 0) {
                continue;
            }
            List<Long> ids = seedIdsByType.computeIfAbsent(type, key -> new ArrayList<>());
            if (!ids.contains(memoryId)) {
                ids.add(memoryId);
            }
        }
        if (seedIdsByType.isEmpty()) {
            return new MemoryRelationsExpandData(List.of(), false, "ok");
        }

        List<MemoryRelationRepository.SourceRelationRow> relations =
                repository.findSeedRelations(userId, agentId, seedIdsByType);
        if (relations.isEmpty()) {
            return new MemoryRelationsExpandData(List.of(), false, "ok");
        }
        // 实体权重 = 关联该实体的种子关系最高置信度（避免重复关系放大权重）
        Map<String, Double> entityWeights = new LinkedHashMap<>();
        for (MemoryRelationRepository.SourceRelationRow row : relations) {
            double weight = row.confidence() == null
                    ? 0.5 : Math.max(0.0, Math.min(1.0, row.confidence().doubleValue()));
            mergeEntityWeight(entityWeights, row.subject(), weight);
            mergeEntityWeight(entityWeights, row.object(), weight);
        }
        List<String> entities = entityWeights.entrySet().stream()
                .sorted(Map.Entry.<String, Double>comparingByValue().reversed())
                .limit(MAX_ENTITIES)
                .map(Map.Entry::getKey)
                .toList();
        if (entities.isEmpty()) {
            return new MemoryRelationsExpandData(List.of(), false, "ok");
        }

        List<MemoryRelationCandidate> candidates = new ArrayList<>();
        Set<Long> seedAgentIds = new LinkedHashSet<>(seedIdsByType.getOrDefault("agent_memory", List.of()));
        Set<Long> seedGlobalIds = new LinkedHashSet<>(seedIdsByType.getOrDefault("global_memory", List.of()));
        if (filter == null || "agent_memory".equals(filter)) {
            List<MemoryRelationRepository.MemoryContentRow> rows =
                    repository.findAgentMemoriesContaining(userId, agentId, entities, seedAgentIds);
            candidates.addAll(scoreRows("agent_memory", rows, entities, entityWeights));
        }
        if (filter == null || "global_memory".equals(filter)) {
            List<MemoryRelationRepository.MemoryContentRow> rows =
                    repository.findGlobalMemoriesContaining(userId, entities, seedGlobalIds);
            candidates.addAll(scoreRows("global_memory", rows, entities, entityWeights));
        }
        candidates.sort(Comparator.comparingDouble(MemoryRelationCandidate::getScore).reversed()
                .thenComparing(MemoryRelationCandidate::getMemoryType)
                .thenComparingLong(MemoryRelationCandidate::getMemoryId));
        if (candidates.size() > topK) {
            candidates = new ArrayList<>(candidates.subList(0, topK));
        }
        return new MemoryRelationsExpandData(candidates, false, "ok");
    }

    private static void mergeEntityWeight(Map<String, Double> entityWeights, String entity, double weight) {
        String normalized = trimToNull(entity);
        if (normalized == null) {
            return;
        }
        entityWeights.merge(normalized, weight, Math::max);
    }

    private static List<MemoryRelationCandidate> scoreRows(String memoryType,
                                                           List<MemoryRelationRepository.MemoryContentRow> rows,
                                                           List<String> entities,
                                                           Map<String, Double> entityWeights) {
        List<MemoryRelationCandidate> scored = new ArrayList<>();
        for (MemoryRelationRepository.MemoryContentRow row : rows) {
            String content = row.content();
            if (content == null || content.isEmpty()) {
                continue;
            }
            String lower = content.toLowerCase(Locale.ROOT);
            double score = 0.0;
            for (String entity : entities) {
                if (lower.contains(entity.toLowerCase(Locale.ROOT))) {
                    score += entityWeights.getOrDefault(entity, 0.0);
                }
            }
            if (score > 0.0) {
                scored.add(new MemoryRelationCandidate(memoryType, row.id(),
                        Math.round(score * 10000d) / 10000d));
            }
        }
        return scored;
    }

    private static String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private static String limit(String value, int maxChars) {
        if (value == null) {
            return null;
        }
        return value.length() > maxChars ? value.substring(0, maxChars) : value;
    }
}

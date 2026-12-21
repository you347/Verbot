package com.verbot.skill.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.dto.response.AgentToolRef;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentWorkflowSkill;
import com.verbot.agent.entity.WorkflowSkill;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentWorkflowSkillMapper;
import com.verbot.agent.mapper.WorkflowSkillMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.skill.dto.request.CallbackSkillDraftRequest;
import com.verbot.skill.dto.response.SkillDraftItem;
import com.verbot.skill.entity.SkillDraft;
import com.verbot.skill.mapper.SkillDraftMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * 技能草案审核流（LA-3 / LA-12）。
 *
 * <ul>
 *   <li>回调创建：Python Reflect 产出的 skill_draft → {@code skill_drafts(pending)}；
 *       校验 Agent/任务归属、{@code required_tools ⊆ Agent 可用工具}、evidence_task_ids 存在且归属当前用户；</li>
 *   <li>人工审核：approve 在同一事务内生成 {@code skills} + {@code agent_skills} 并回写草案；
 *       reject 只改草案状态，不影响 skills；</li>
 *   <li>审计：创建成功写 canonical 事件 {@code skill_draft_created}（payload 只含 ID/计数）。</li>
 * </ul>
 */
@Service
public class SkillDraftService {

    private static final Logger log = LoggerFactory.getLogger(SkillDraftService.class);

    public static final Set<String> STATUSES = Set.of("pending", "approved", "rejected", "superseded");

    private static final int NAME_MAX = 80;
    private static final int DESC_MAX = 500;
    private static final int TRIGGER_MAX = 500;
    private static final int WORKFLOW_MAX = 2000;
    private static final int CONSTRAINTS_MAX = 8000;
    private static final int CODE_MAX = 40;

    private final SkillDraftMapper skillDraftMapper;
    private final AgentMapper agentMapper;
    private final TaskMapper taskMapper;
    private final WorkflowSkillMapper workflowSkillMapper;
    private final AgentWorkflowSkillMapper agentWorkflowSkillMapper;
    private final AgentConfigAssembler agentConfigAssembler;
    private final CallbackDedupStore callbackDedupStore;
    private final EventStore eventStore;
    private final ObjectMapper objectMapper;

    public SkillDraftService(SkillDraftMapper skillDraftMapper,
                             AgentMapper agentMapper,
                             TaskMapper taskMapper,
                             WorkflowSkillMapper workflowSkillMapper,
                             AgentWorkflowSkillMapper agentWorkflowSkillMapper,
                             AgentConfigAssembler agentConfigAssembler,
                             CallbackDedupStore callbackDedupStore,
                             EventStore eventStore,
                             ObjectMapper objectMapper) {
        this.skillDraftMapper = skillDraftMapper;
        this.agentMapper = agentMapper;
        this.taskMapper = taskMapper;
        this.workflowSkillMapper = workflowSkillMapper;
        this.agentWorkflowSkillMapper = agentWorkflowSkillMapper;
        this.agentConfigAssembler = agentConfigAssembler;
        this.callbackDedupStore = callbackDedupStore;
        this.eventStore = eventStore;
        this.objectMapper = objectMapper;
    }

    // ---------------------------------------------------------------------
    // 回调创建（X-Internal-Key）
    // ---------------------------------------------------------------------

    @Transactional
    public Long createFromCallback(CallbackSkillDraftRequest request) {
        if (request == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请求体不能为空");
        }
        Long agentId = request.getAgentId();
        if (agentId == null || agentId <= 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "agent_id 非法");
        }
        String name = requireText(request.getName(), "name", NAME_MAX);
        String description = requireText(request.getDescription(), "description", DESC_MAX);
        String triggerText = optionalText(request.getTriggerText(), "trigger_text", TRIGGER_MAX);
        String workflow = requireText(request.getWorkflow(), "workflow", WORKFLOW_MAX);
        String constraints = optionalText(request.getConstraints(), "constraints", CONSTRAINTS_MAX);

        List<String> requiredTools = normalizeTools(request.getRequiredTools());
        List<Long> evidenceTaskIds = normalizeEvidenceTaskIds(request.getEvidenceTaskIds());
        if (evidenceTaskIds.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "evidence_task_ids 不能为空");
        }

        Agent agent = agentMapper.selectById(agentId);
        if (agent == null || Boolean.TRUE.equals(agent.getIsDeleted())) {
            throw new BusinessException(ResultCode.AGENT_NOT_FOUND);
        }
        Long ownerUserId = agent.getUserId();
        if (ownerUserId == null || ownerUserId <= 0) {
            throw new BusinessException(ResultCode.FORBIDDEN, "Agent 归属非法");
        }
        if (request.getUserId() != null && !request.getUserId().equals(ownerUserId)) {
            throw new BusinessException(ResultCode.FORBIDDEN, "user_id 与 Agent 归属不一致");
        }
        Long taskId = request.getTaskId();
        if (taskId != null) {
            Task task = taskMapper.selectById(taskId);
            if (task == null || (task.getIsDeleted() != null && task.getIsDeleted() != 0)) {
                throw new BusinessException(ResultCode.NOT_FOUND, "任务不存在");
            }
            if (!ownerUserId.equals(task.getUserId()) || !agentId.equals(task.getAgentId())) {
                throw new BusinessException(ResultCode.FORBIDDEN, "任务归属与 Agent 不一致");
            }
        }
        for (Long evidenceTaskId : evidenceTaskIds) {
            Task evidenceTask = taskMapper.selectById(evidenceTaskId);
            if (evidenceTask == null || (evidenceTask.getIsDeleted() != null && evidenceTask.getIsDeleted() != 0)) {
                throw new BusinessException(ResultCode.NOT_FOUND, "来源任务不存在");
            }
            if (!ownerUserId.equals(evidenceTask.getUserId())) {
                throw new BusinessException(ResultCode.FORBIDDEN, "来源任务不属于当前用户");
            }
        }
        // required_tools ⊆ Agent 可用工具（越界直接拒绝，不落库）
        Set<String> availableTools = availableTools(agentId);
        for (String tool : requiredTools) {
            if (!availableTools.contains(tool)) {
                throw new BusinessException(ResultCode.PARAM_INVALID,
                        "required_tools 超出 Agent 可用工具：" + tool);
            }
        }

        String requestId = request.getRequestId();
        String runId = request.getRunId() == null ? null : request.getRunId().trim();
        if (runId != null && runId.length() > 36) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "run_id 超过 36 字符");
        }
        if (!callbackDedupStore.claim("skill_draft", requestId, taskId)) {
            return findExistingDraftId(agentId, name, workflow);
        }

        LocalDateTime now = LocalDateTime.now();
        SkillDraft draft = new SkillDraft();
        draft.setUserId(ownerUserId);
        draft.setAgentId(agentId);
        draft.setName(name);
        draft.setDescription(description);
        draft.setTriggerText(triggerText);
        draft.setWorkflow(workflow);
        draft.setConstraints(constraints);
        draft.setRequiredTools(writeStringList(requiredTools));
        draft.setEvidenceTaskIds(writeLongList(evidenceTaskIds));
        draft.setStatus("pending");
        draft.setApprovedSkillId(null);
        draft.setReviewedBy(null);
        draft.setReviewedAt(null);
        draft.setCreatedAt(now);
        draft.setUpdatedAt(now);
        skillDraftMapper.insert(draft);
        log.info("技能草案落库（pending）：id={} agent_id={} required_tools={}",
                draft.getId(), agentId, requiredTools.size());

        emitSkillDraftCreated(draft, taskId != null ? taskId : evidenceTaskIds.get(0),
                runId == null || runId.isEmpty() ? null : runId, requiredTools.size());
        return draft.getId();
    }

    private Long findExistingDraftId(Long agentId, String name, String workflow) {
        SkillDraft existing = skillDraftMapper.selectOne(Wrappers.<SkillDraft>lambdaQuery()
                .eq(SkillDraft::getAgentId, agentId)
                .eq(SkillDraft::getName, name)
                .eq(SkillDraft::getWorkflow, workflow)
                .orderByDesc(SkillDraft::getId)
                .last("LIMIT 1"));
        return existing == null ? null : existing.getId();
    }

    private void emitSkillDraftCreated(SkillDraft draft, Long taskId, String runId, int requiredToolsCount) {
        try {
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("draft_id", draft.getId());
            payload.put("agent_id", draft.getAgentId());
            payload.put("required_tools_count", requiredToolsCount);
            eventStore.appendBusinessEvent(new EventStore.BusinessEvent(
                    taskId,
                    runId,
                    "skill_draft_created",
                    objectMapper.writeValueAsString(payload),
                    "java",
                    null,
                    "skill_draft:" + draft.getId() + ":created",
                    LocalDateTime.now()));
        } catch (RuntimeException e) {
            // 非关键审计事件：写入失败不阻断草案落库
            log.warn("skill_draft_created 事件写入失败（不阻断草案落库）：draft_id={} error={}",
                    draft.getId(), e.getClass().getSimpleName());
        }
    }

    // ---------------------------------------------------------------------
    // 审核 API（用户侧 JWT，owner-only）
    // ---------------------------------------------------------------------

    public List<SkillDraftItem> listDrafts(String status) {
        long userId = requireLoginUserId();
        String normalized = StringUtils.hasText(status) ? status.trim().toLowerCase(Locale.ROOT) : "pending";
        if (!STATUSES.contains(normalized)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "status 只能是 pending/approved/rejected/superseded");
        }
        return skillDraftMapper.selectList(Wrappers.<SkillDraft>lambdaQuery()
                        .eq(SkillDraft::getUserId, userId)
                        .eq(SkillDraft::getStatus, normalized)
                        .orderByDesc(SkillDraft::getCreatedAt)
                        .orderByDesc(SkillDraft::getId))
                .stream().map(this::toItem).toList();
    }

    @Transactional
    public SkillDraftItem approve(long draftId) {
        long userId = requireLoginUserId();
        SkillDraft draft = findOwnedDraft(userId, draftId);
        if ("approved".equals(draft.getStatus())) {
            return toItem(draft);
        }
        if (!"pending".equals(draft.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "草案当前状态不接受审核操作");
        }

        LocalDateTime now = LocalDateTime.now();
        String skillCode = uniqueSkillCode(slugify(draft.getName(), draftId));
        WorkflowSkill skill = new WorkflowSkill();
        skill.setSkillCode(skillCode);
        skill.setName(draft.getName());
        skill.setDescription(draft.getDescription());
        skill.setTriggerText(draft.getTriggerText());
        skill.setWorkflow(draft.getWorkflow());
        skill.setConstraints(draft.getConstraints());
        skill.setRequiredTools(draft.getRequiredTools());
        skill.setPhase("P1");
        skill.setIsActive(true);
        skill.setCreatedAt(now);
        skill.setUpdatedAt(now);
        workflowSkillMapper.insert(skill);
        if (skill.getId() == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "技能创建失败");
        }

        AgentWorkflowSkill relation = new AgentWorkflowSkill();
        relation.setAgentId(draft.getAgentId());
        relation.setSkillId(skill.getId());
        relation.setCreatedAt(now);
        relation.setUpdatedAt(now);
        agentWorkflowSkillMapper.insert(relation);

        int updated = skillDraftMapper.update(null, Wrappers.<SkillDraft>lambdaUpdate()
                .eq(SkillDraft::getId, draftId)
                .eq(SkillDraft::getUserId, userId)
                .eq(SkillDraft::getStatus, "pending")
                .set(SkillDraft::getStatus, "approved")
                .set(SkillDraft::getApprovedSkillId, skill.getId())
                .set(SkillDraft::getReviewedBy, userId)
                .set(SkillDraft::getReviewedAt, now)
                .set(SkillDraft::getUpdatedAt, now));
        if (updated == 0) {
            SkillDraft current = findOwnedDraft(userId, draftId);
            if ("approved".equals(current.getStatus())) {
                return toItem(current);
            }
            throw new BusinessException(ResultCode.PARAM_INVALID, "草案状态已变化，审核未生效");
        }
        log.info("技能草案已采纳：draft_id={} skill_id={} skill_code={} agent_id={}",
                draftId, skill.getId(), skillCode, draft.getAgentId());
        return toItem(findOwnedDraft(userId, draftId));
    }

    @Transactional
    public SkillDraftItem reject(long draftId) {
        long userId = requireLoginUserId();
        SkillDraft draft = findOwnedDraft(userId, draftId);
        if ("rejected".equals(draft.getStatus())) {
            return toItem(draft);
        }
        if (!"pending".equals(draft.getStatus())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "草案当前状态不接受审核操作");
        }
        LocalDateTime now = LocalDateTime.now();
        int updated = skillDraftMapper.update(null, Wrappers.<SkillDraft>lambdaUpdate()
                .eq(SkillDraft::getId, draftId)
                .eq(SkillDraft::getUserId, userId)
                .eq(SkillDraft::getStatus, "pending")
                .set(SkillDraft::getStatus, "rejected")
                .set(SkillDraft::getReviewedBy, userId)
                .set(SkillDraft::getReviewedAt, now)
                .set(SkillDraft::getUpdatedAt, now));
        if (updated == 0) {
            SkillDraft current = findOwnedDraft(userId, draftId);
            if ("rejected".equals(current.getStatus())) {
                return toItem(current);
            }
            throw new BusinessException(ResultCode.PARAM_INVALID, "草案状态已变化，审核未生效");
        }
        log.info("技能草案已拒绝：draft_id={} agent_id={}", draftId, draft.getAgentId());
        return toItem(findOwnedDraft(userId, draftId));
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

    private SkillDraft findOwnedDraft(long userId, long draftId) {
        SkillDraft draft = skillDraftMapper.selectOne(Wrappers.<SkillDraft>lambdaQuery()
                .eq(SkillDraft::getId, draftId)
                .eq(SkillDraft::getUserId, userId)
                .last("LIMIT 1"));
        if (draft == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "技能草案不存在");
        }
        return draft;
    }

    private Set<String> availableTools(Long agentId) {
        Set<String> tools = new LinkedHashSet<>();
        try {
            List<AgentToolRef> refs = agentConfigAssembler.loadToolRefs(agentId);
            if (refs != null) {
                for (AgentToolRef ref : refs) {
                    if (ref != null && StringUtils.hasText(ref.getToolCode())) {
                        tools.add(ref.getToolCode().trim());
                    }
                }
            }
        } catch (RuntimeException e) {
            log.warn("读取 Agent 可用工具失败：agent_id={} error={}", agentId, e.getClass().getSimpleName());
        }
        return tools;
    }

    private String uniqueSkillCode(String base) {
        String candidate = base;
        if (skillCodeExists(candidate)) {
            for (int version = 2; version <= 999; version++) {
                String suffix = "_v" + version;
                int keep = Math.max(1, CODE_MAX - suffix.length());
                String prefix = base.length() > keep ? base.substring(0, keep) : base;
                candidate = prefix + suffix;
                if (!skillCodeExists(candidate)) {
                    break;
                }
            }
        }
        return candidate;
    }

    private boolean skillCodeExists(String skillCode) {
        Long count = workflowSkillMapper.selectCount(Wrappers.<WorkflowSkill>lambdaQuery()
                .eq(WorkflowSkill::getSkillCode, skillCode));
        return count != null && count > 0;
    }

    private static String slugify(String name, long draftId) {
        String text = name == null ? "" : name.trim().toLowerCase(Locale.ROOT);
        StringBuilder builder = new StringBuilder();
        boolean lastUnderscore = false;
        for (int i = 0; i < text.length(); i++) {
            char ch = text.charAt(i);
            if ((ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9')) {
                builder.append(ch);
                lastUnderscore = false;
            } else if (!lastUnderscore && builder.length() > 0) {
                builder.append('_');
                lastUnderscore = true;
            }
        }
        while (builder.length() > 0 && builder.charAt(builder.length() - 1) == '_') {
            builder.setLength(builder.length() - 1);
        }
        String code = builder.toString();
        if (code.isEmpty()) {
            code = "skill_" + draftId;
        }
        if (code.length() > CODE_MAX) {
            code = code.substring(0, CODE_MAX);
        }
        return code;
    }

    private static String requireText(String value, String field, int max) {
        if (!StringUtils.hasText(value)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, field + " 不能为空");
        }
        String text = value.trim();
        if (text.length() > max) {
            throw new BusinessException(ResultCode.PARAM_INVALID, field + " 不能超过 " + max + " 字符");
        }
        return text;
    }

    private static String optionalText(String value, String field, int max) {
        if (value == null) {
            return null;
        }
        String text = value.trim();
        if (text.length() > max) {
            throw new BusinessException(ResultCode.PARAM_INVALID, field + " 不能超过 " + max + " 字符");
        }
        return text.isEmpty() ? null : text;
    }

    private static List<String> normalizeTools(List<String> raw) {
        if (raw == null) {
            return List.of();
        }
        if (raw.size() > 20) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "required_tools 最多 20 项");
        }
        LinkedHashSet<String> tools = new LinkedHashSet<>();
        for (String item : raw) {
            if (!StringUtils.hasText(item)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "required_tools 含空项");
            }
            String code = item.trim();
            if (code.length() > 64) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "required_tools 项超长");
            }
            tools.add(code);
        }
        return new ArrayList<>(tools);
    }

    private static List<Long> normalizeEvidenceTaskIds(List<Long> raw) {
        if (raw == null || raw.isEmpty()) {
            return List.of();
        }
        if (raw.size() > 20) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "evidence_task_ids 最多 20 项");
        }
        LinkedHashSet<Long> ids = new LinkedHashSet<>();
        for (Long id : raw) {
            if (id == null || id <= 0) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "evidence_task_ids 含非法 ID");
            }
            ids.add(id);
        }
        return new ArrayList<>(ids);
    }

    private String writeStringList(List<String> values) {
        if (values == null || values.isEmpty()) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(values);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "required_tools 序列化失败");
        }
    }

    private String writeLongList(List<Long> values) {
        try {
            return objectMapper.writeValueAsString(values);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "evidence_task_ids 序列化失败");
        }
    }

    private List<String> parseStringList(String json) {
        if (!StringUtils.hasText(json)) {
            return List.of();
        }
        try {
            List<?> raw = objectMapper.readValue(json, List.class);
            List<String> values = new ArrayList<>();
            for (Object item : raw) {
                if (item != null) {
                    values.add(String.valueOf(item));
                }
            }
            return values;
        } catch (RuntimeException e) {
            return List.of();
        }
    }

    private List<Long> parseLongList(String json) {
        if (!StringUtils.hasText(json)) {
            return List.of();
        }
        try {
            List<?> raw = objectMapper.readValue(json, List.class);
            List<Long> values = new ArrayList<>();
            for (Object item : raw) {
                if (item instanceof Number number) {
                    values.add(number.longValue());
                } else if (item != null) {
                    try {
                        values.add(Long.parseLong(String.valueOf(item)));
                    } catch (NumberFormatException ignored) {
                        // 非法项跳过
                    }
                }
            }
            return values;
        } catch (RuntimeException e) {
            return List.of();
        }
    }

    private SkillDraftItem toItem(SkillDraft draft) {
        SkillDraftItem item = new SkillDraftItem();
        item.setId(draft.getId());
        item.setUserId(draft.getUserId());
        item.setAgentId(draft.getAgentId());
        item.setName(draft.getName());
        item.setDescription(draft.getDescription());
        item.setTriggerText(draft.getTriggerText());
        item.setWorkflow(draft.getWorkflow());
        item.setConstraints(draft.getConstraints());
        item.setRequiredTools(parseStringList(draft.getRequiredTools()));
        item.setEvidenceTaskIds(parseLongList(draft.getEvidenceTaskIds()));
        item.setStatus(draft.getStatus());
        item.setApprovedSkillId(draft.getApprovedSkillId());
        item.setReviewedBy(draft.getReviewedBy());
        item.setReviewedAt(draft.getReviewedAt());
        item.setCreatedAt(draft.getCreatedAt());
        item.setUpdatedAt(draft.getUpdatedAt());
        return item;
    }
}

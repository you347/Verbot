package com.verbot.agent.support;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.client.dto.SkillRefPayload;
import com.verbot.agent.client.dto.ToolRefPayload;
import com.verbot.agent.dto.response.AgentSkillRef;
import com.verbot.agent.dto.response.AgentToolRef;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.AgentWorkflowSkill;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.entity.WorkflowSkill;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.AgentWorkflowSkillMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.agent.mapper.WorkflowSkillMapper;

import tools.jackson.databind.ObjectMapper;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.List;
import java.util.Objects;

/**
 * Agent 配置装配器：工具（可执行能力）与工作流技能（方法论）分层下发。
 */
@Component
public class AgentConfigAssembler {

    private final AgentSkillMapper agentToolMapper;
    private final SkillMapper toolMapper;
    private final AgentWorkflowSkillMapper agentSkillMapper;
    private final WorkflowSkillMapper skillMapper;
    private final ObjectMapper objectMapper;

    @Autowired
    public AgentConfigAssembler(AgentSkillMapper agentToolMapper, SkillMapper toolMapper,
                                AgentWorkflowSkillMapper agentSkillMapper,
                                WorkflowSkillMapper skillMapper, ObjectMapper objectMapper) {
        this.agentToolMapper = agentToolMapper;
        this.toolMapper = toolMapper;
        this.agentSkillMapper = agentSkillMapper;
        this.skillMapper = skillMapper;
        this.objectMapper = objectMapper;
    }

    /** 兼容既有单测的两参构造：只有工具、没有工作流技能。 */
    public AgentConfigAssembler(AgentSkillMapper agentToolMapper, SkillMapper toolMapper) {
        this(agentToolMapper, toolMapper, null, null, null);
    }

    /** 读取 Agent 绑定的原子工具（按关联表顺序）。 */
    public List<AgentToolRef> loadToolRefs(long agentId) {
        List<AgentSkill> relations = agentToolMapper.selectList(
                Wrappers.<AgentSkill>lambdaQuery().eq(AgentSkill::getAgentId, agentId));
        if (relations.isEmpty()) return List.of();
        List<Long> ids = relations.stream().map(AgentSkill::getSkillId).distinct().toList();
        List<Skill> tools = toolMapper.selectByIds(ids);
        List<AgentToolRef> refs = new ArrayList<>();
        for (Skill tool : tools) {
            refs.add(new AgentToolRef(tool.getId(), tool.getSkillCode(), tool.getName(),
                    tool.getRiskLevel()));
        }
        return refs;
    }

    /** 读取 Agent 绑定的工作流技能（按关联表顺序）。 */
    public List<AgentSkillRef> loadSkillRefs(long agentId) {
        if (agentSkillMapper == null || skillMapper == null) {
            return List.of();
        }
        List<AgentWorkflowSkill> relations = agentSkillMapper.selectList(
                Wrappers.<AgentWorkflowSkill>lambdaQuery()
                        .eq(AgentWorkflowSkill::getAgentId, agentId));
        if (relations.isEmpty()) return List.of();
        List<Long> ids = relations.stream().map(AgentWorkflowSkill::getSkillId).distinct().toList();
        List<WorkflowSkill> skills = skillMapper.selectByIds(ids);
        List<AgentSkillRef> refs = new ArrayList<>();
        for (WorkflowSkill skill : skills) {
            refs.add(new AgentSkillRef(skill.getId(), skill.getSkillCode(), skill.getName()));
        }
        return refs;
    }

    /** 装配下发 Python 的 Agent 完整配置（不含密钥）。 */
    public AgentConfigPayload assemble(Agent agent, String apiKeyAlias) {
        AgentConfigPayload config = new AgentConfigPayload();
        config.setId(agent.getId());
        config.setUserId(agent.getUserId());
        config.setName(agent.getName());
        config.setRoleDescription(agent.getRoleDescription());
        config.setSystemPrompt(agent.getSystemPrompt());
        config.setApiKeyId(agent.getApiKeyId());
        config.setModelName(agent.getModelName());
        config.setMaxTurns(agent.getMaxTurns());
        config.setMemoryEnabled(agent.getMemoryEnabled());
        config.setTemperature(agent.getTemperature());
        config.setWorkspacePath(agent.getWorkspacePath());
        config.setStatus(agent.getStatus());
        config.setLastRunAt(agent.getLastRunAt());
        config.setIsDeleted(agent.getIsDeleted());
        config.setExpireAt(agent.getExpireAt());
        config.setCreatedAt(agent.getCreatedAt());
        config.setUpdatedAt(agent.getUpdatedAt());
        config.setApiKeyAlias(apiKeyAlias);
        config.setTools(loadToolRefs(agent.getId()).stream()
                .map(ref -> new ToolRefPayload(ref.getId(), ref.getToolCode(), ref.getName(),
                        ref.getRiskLevel()))
                .toList());
        config.setSkills(loadSkillPayloads(agent.getId()));
        config.setWorkspaceId(agent.getWorkspaceId());
        config.setCapabilityContract(agent.getCapabilityContract());
        config.setCapabilityTags(agent.getCapabilityTags());
        config.setInfoTypes(agent.getInfoTypes());
        config.setCommPermissions(agent.getCommPermissions());
        return config;
    }

    private List<SkillRefPayload> loadSkillPayloads(long agentId) {
        if (agentSkillMapper == null || skillMapper == null) {
            return List.of();
        }
        List<AgentWorkflowSkill> relations = agentSkillMapper.selectList(
                Wrappers.<AgentWorkflowSkill>lambdaQuery()
                        .eq(AgentWorkflowSkill::getAgentId, agentId));
        if (relations.isEmpty()) return List.of();
        List<Long> ids = relations.stream().map(AgentWorkflowSkill::getSkillId).distinct().toList();
        List<SkillRefPayload> payloads = new ArrayList<>();
        for (WorkflowSkill skill : skillMapper.selectByIds(ids)) {
            if (skill == null) continue;
            payloads.add(new SkillRefPayload(skill.getId(), skill.getSkillCode(), skill.getName(),
                    skill.getTriggerText(), skill.getWorkflow(), skill.getConstraints(),
                    parseStringList(skill.getRequiredTools())));
        }
        payloads.removeIf(Objects::isNull);
        return payloads;
    }

    @SuppressWarnings("unchecked")
    private List<String> parseStringList(String json) {
        if (json == null || json.isBlank() || objectMapper == null) return null;
        try {
            List<Object> raw = objectMapper.readValue(json, List.class);
            return raw.stream().filter(v -> v != null).map(String::valueOf).toList();
        } catch (RuntimeException e) {
            return null;
        }
    }
}
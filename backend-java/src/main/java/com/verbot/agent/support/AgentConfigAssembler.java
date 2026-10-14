package com.verbot.agent.support;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.client.dto.SkillRefPayload;
import com.verbot.agent.dto.response.AgentSkillRef;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.SkillMapper;

import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.List;

/**
 * Agent 配置装配器：把 {@link Agent} 实体（含绑定的 Skill）装配为下发 Python 的
 * {@link AgentConfigPayload}，供 agent 与 task 两个模块共用，避免重复实现。
 *
 * <p>安全说明：本类<b>不</b>接触模型密钥；密钥由调用方解密后经
 * {@code AgentStartPayload.apiKey} 单列下发。</p>
 */
@Component
public class AgentConfigAssembler {

    private final AgentSkillMapper agentSkillMapper;

    private final SkillMapper skillMapper;

    public AgentConfigAssembler(AgentSkillMapper agentSkillMapper, SkillMapper skillMapper) {
        this.agentSkillMapper = agentSkillMapper;
        this.skillMapper = skillMapper;
    }

    /** 读取 Agent 绑定的 Skill 简要信息（按关联表顺序）。 */
    public List<AgentSkillRef> loadSkillRefs(long agentId) {
        List<AgentSkill> relations = agentSkillMapper.selectList(
                Wrappers.<AgentSkill>lambdaQuery().eq(AgentSkill::getAgentId, agentId));
        if (relations.isEmpty()) {
            return List.of();
        }
        List<Long> skillIds = relations.stream().map(AgentSkill::getSkillId).distinct().toList();
        List<Skill> skills = skillMapper.selectByIds(skillIds);
        List<AgentSkillRef> refs = new ArrayList<>();
        for (Skill skill : skills) {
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
        config.setSkills(loadSkillRefs(agent.getId()).stream()
                .map(ref -> new SkillRefPayload(ref.getId(), ref.getSkillCode(), ref.getName()))
                .toList());
        config.setWorkspaceId(agent.getWorkspaceId());
        // M1 能力元数据以原始 JSON 文本原样下发 Python（Python 侧 AgentConfig 以 str 承载）。
        config.setCapabilityContract(agent.getCapabilityContract());
        config.setCapabilityTags(agent.getCapabilityTags());
        config.setInfoTypes(agent.getInfoTypes());
        config.setCommPermissions(agent.getCommPermissions());
        return config;
    }
}
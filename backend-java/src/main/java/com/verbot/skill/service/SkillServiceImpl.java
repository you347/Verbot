package com.verbot.skill.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.WorkflowSkill;
import com.verbot.agent.mapper.WorkflowSkillMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.skill.dto.response.SkillDetail;
import com.verbot.skill.dto.response.SkillListItem;

import tools.jackson.databind.ObjectMapper;

import org.springframework.stereotype.Service;

import java.util.List;

/** 工作流技能目录实现（只读；数据源 skills）。 */
@Service
public class SkillServiceImpl implements SkillService {

    private final WorkflowSkillMapper skillMapper;
    private final ObjectMapper objectMapper;

    public SkillServiceImpl(WorkflowSkillMapper skillMapper, ObjectMapper objectMapper) {
        this.skillMapper = skillMapper;
        this.objectMapper = objectMapper;
    }

    @Override
    public List<SkillListItem> list() {
        return skillMapper.selectList(Wrappers.<WorkflowSkill>lambdaQuery()
                        .orderByAsc(WorkflowSkill::getId))
                .stream().map(this::toListItem).toList();
    }

    @Override
    public SkillDetail getDetail(long skillId) {
        WorkflowSkill skill = skillMapper.selectById(skillId);
        if (skill == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "Skill 不存在");
        }
        SkillDetail detail = new SkillDetail();
        detail.setId(skill.getId());
        detail.setSkillCode(skill.getSkillCode());
        detail.setName(skill.getName());
        detail.setDescription(skill.getDescription());
        detail.setTriggerText(skill.getTriggerText());
        detail.setWorkflow(skill.getWorkflow());
        detail.setConstraints(skill.getConstraints());
        detail.setRequiredTools(parseStringList(skill.getRequiredTools()));
        detail.setPhase(skill.getPhase());
        detail.setIsActive(skill.getIsActive());
        return detail;
    }

    private SkillListItem toListItem(WorkflowSkill skill) {
        SkillListItem item = new SkillListItem();
        item.setId(skill.getId());
        item.setSkillCode(skill.getSkillCode());
        item.setName(skill.getName());
        item.setDescription(skill.getDescription());
        item.setTriggerText(skill.getTriggerText());
        item.setPhase(skill.getPhase());
        item.setIsActive(skill.getIsActive());
        return item;
    }

    private List<String> parseStringList(String json) {
        if (json == null || json.isBlank()) return null;
        try {
            List<Object> raw = objectMapper.readValue(json, List.class);
            return raw.stream().filter(v -> v != null).map(String::valueOf).toList();
        } catch (RuntimeException e) {
            return null;
        }
    }
}
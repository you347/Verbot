package com.verbot.tool.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.tool.dto.response.ToolDetail;
import com.verbot.tool.dto.response.ToolListItem;

import tools.jackson.databind.ObjectMapper;

import org.springframework.stereotype.Service;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** 原子工具目录实现（只读；数据源 tools，Java 实体沿用历史命名 Skill）。 */
@Service
public class ToolServiceImpl implements ToolService {

    private final SkillMapper toolMapper;
    private final ObjectMapper objectMapper;

    public ToolServiceImpl(SkillMapper toolMapper, ObjectMapper objectMapper) {
        this.toolMapper = toolMapper;
        this.objectMapper = objectMapper;
    }

    @Override
    public List<ToolListItem> list() {
        return toolMapper.selectList(Wrappers.<Skill>lambdaQuery().orderByAsc(Skill::getId))
                .stream().map(this::toListItem).toList();
    }

    @Override
    public ToolDetail getDetail(long toolId) {
        Skill tool = toolMapper.selectById(toolId);
        if (tool == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "Tool 不存在");
        }
        ToolDetail detail = new ToolDetail();
        detail.setId(tool.getId());
        detail.setToolCode(tool.getSkillCode());
        detail.setName(tool.getName());
        detail.setDescription(tool.getDescription());
        detail.setParameters(parseParameters(tool.getParameters()));
        detail.setRiskLevel(tool.getRiskLevel());
        detail.setPhase(tool.getPhase());
        detail.setIsActive(tool.getIsActive());
        return detail;
    }

    private ToolListItem toListItem(Skill tool) {
        ToolListItem item = new ToolListItem();
        item.setId(tool.getId());
        item.setToolCode(tool.getSkillCode());
        item.setName(tool.getName());
        item.setDescription(tool.getDescription());
        item.setRiskLevel(tool.getRiskLevel());
        item.setPhase(tool.getPhase());
        item.setIsActive(tool.getIsActive());
        return item;
    }

    @SuppressWarnings("unchecked")
    private Map<String, String> parseParameters(String json) {
        if (json == null || json.isBlank()) return null;
        try {
            Map<String, Object> raw = objectMapper.readValue(json, Map.class);
            Map<String, String> result = new LinkedHashMap<>();
            for (Map.Entry<String, Object> entry : raw.entrySet()) {
                Object value = entry.getValue();
                result.put(entry.getKey(), value == null ? null : String.valueOf(value));
            }
            return result;
        } catch (RuntimeException e) {
            return null;
        }
    }
}
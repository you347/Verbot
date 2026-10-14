package com.verbot.skill.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.skill.dto.response.SkillDetail;
import com.verbot.skill.dto.response.SkillListItem;

import tools.jackson.databind.ObjectMapper;

import org.springframework.stereotype.Service;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Skill 服务实现（只读）。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>只读：不提供任何写入路径；数据源 {@code skills} 表由 {@code seed.sql} 预置；</li>
 *   <li>{@code parameters} 在库中为 JSON 字符串，对外按契约输出为对象
 *       （键为参数名，值为类型字符串）；解析失败不伪造数据，降级为 {@code null} 并记录告警。</li>
 * </ul>
 */
@Service
public class SkillServiceImpl implements SkillService {

    private final SkillMapper skillMapper;

    private final ObjectMapper objectMapper;

    public SkillServiceImpl(SkillMapper skillMapper, ObjectMapper objectMapper) {
        this.skillMapper = skillMapper;
        this.objectMapper = objectMapper;
    }

    @Override
    public List<SkillListItem> list() {
        return skillMapper.selectList(Wrappers.<Skill>lambdaQuery()
                        .orderByAsc(Skill::getId))
                .stream().map(this::toListItem).toList();
    }

    @Override
    public SkillDetail getDetail(long skillId) {
        Skill skill = skillMapper.selectById(skillId);
        if (skill == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "Skill 不存在");
        }
        SkillDetail detail = new SkillDetail();
        detail.setId(skill.getId());
        detail.setSkillCode(skill.getSkillCode());
        detail.setName(skill.getName());
        detail.setDescription(skill.getDescription());
        detail.setParameters(parseParameters(skill.getParameters()));
        detail.setPhase(skill.getPhase());
        detail.setIsActive(skill.getIsActive());
        return detail;
    }

    private SkillListItem toListItem(Skill skill) {
        SkillListItem item = new SkillListItem();
        item.setId(skill.getId());
        item.setSkillCode(skill.getSkillCode());
        item.setName(skill.getName());
        item.setDescription(skill.getDescription());
        item.setPhase(skill.getPhase());
        item.setIsActive(skill.getIsActive());
        return item;
    }

    /**
     * 解析 {@code skills.parameters} JSON 字符串为 {@code Map<String,String>}。
     *
     * <p>契约定义参数值为字符串类型；若实际值非字符串（如对象/数字），取其字符串形态，
     * 保证不因单条数据形态异常而整体失败。空值或解析失败返回 {@code null}（不伪造）。</p>
     */
    @SuppressWarnings("unchecked")
    private Map<String, String> parseParameters(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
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

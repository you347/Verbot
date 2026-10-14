package com.verbot.skill.dto.response;

import java.util.Map;

/**
 * 内置 Skill 详情，对应 {@code contracts/openapi/java-api.yaml#SkillDetail}（文档 6.2）。
 *
 * <p>{@code parameters} 在库中以 JSON 字符串存储（{@code skills.parameters}），
 * 对外按契约输出为对象（键为参数名，值为类型字符串）。</p>
 */
public class SkillDetail {

    private Long id;

    private String skillCode;

    private String name;

    private String description;

    /** 参数定义：键为参数名，值为类型字符串（如 {@code {"path":"string"}}）。 */
    private Map<String, String> parameters;

    private String phase;

    private Boolean isActive;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getSkillCode() {
        return skillCode;
    }

    public void setSkillCode(String skillCode) {
        this.skillCode = skillCode;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }

    public Map<String, String> getParameters() {
        return parameters;
    }

    public void setParameters(Map<String, String> parameters) {
        this.parameters = parameters;
    }

    public String getPhase() {
        return phase;
    }

    public void setPhase(String phase) {
        this.phase = phase;
    }

    public Boolean getIsActive() {
        return isActive;
    }

    public void setIsActive(Boolean isActive) {
        this.isActive = isActive;
    }
}

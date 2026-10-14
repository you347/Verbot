package com.verbot.skill.dto.response;

/**
 * 内置 Skill 列表项，对应 {@code contracts/openapi/java-api.yaml#SkillListItem}（文档 6.1）。
 *
 * <p>对外字段经 Jackson snake_case 映射为
 * {@code id / skill_code / name / description / phase / is_active}。</p>
 */
public class SkillListItem {

    private Long id;

    private String skillCode;

    private String name;

    private String description;

    /** 引入阶段：P0/P1/P2。 */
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

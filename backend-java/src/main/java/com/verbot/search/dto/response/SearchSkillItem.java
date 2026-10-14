package com.verbot.search.dto.response;

/**
 * 全局搜索命中 Skill 项，对应 {@code contracts/openapi/java-api.yaml#SearchData.skills} 项。
 */
public class SearchSkillItem {

    private Long id;

    private String skillCode;

    private String name;

    private String description;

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
}

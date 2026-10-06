package com.verbot.agent.dto.response;

/**
 * Agent 绑定的 Skill 简要信息，对应 {@code java-api.yaml#AgentSkillRef} /
 * {@code python-internal.yaml#SkillRef}。
 */
public class AgentSkillRef {

    private Long id;

    private String skillCode;

    private String name;

    public AgentSkillRef() {
    }

    public AgentSkillRef(Long id, String skillCode, String name) {
        this.id = id;
        this.skillCode = skillCode;
        this.name = name;
    }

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
}
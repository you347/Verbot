package com.verbot.agent.client.dto;

/**
 * 下发 Python 的 Skill 简要信息，对应 {@code python-internal.yaml#SkillRef}。
 */
public class SkillRefPayload {

    private Long id;

    private String skillCode;

    private String name;

    public SkillRefPayload() {
    }

    public SkillRefPayload(Long id, String skillCode, String name) {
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
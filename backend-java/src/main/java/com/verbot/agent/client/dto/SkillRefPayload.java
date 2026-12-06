package com.verbot.agent.client.dto;

import java.util.List;

/** 下发 Python 的工作流技能（方法论层）。 */
public class SkillRefPayload {
    private Long id;
    private String skillCode;
    private String name;
    private String triggerText;
    private String workflow;
    private String constraints;
    private List<String> requiredTools;

    public SkillRefPayload() {
    }

    public SkillRefPayload(Long id, String skillCode, String name, String triggerText,
                           String workflow, String constraints, List<String> requiredTools) {
        this.id = id;
        this.skillCode = skillCode;
        this.name = name;
        this.triggerText = triggerText;
        this.workflow = workflow;
        this.constraints = constraints;
        this.requiredTools = requiredTools;
    }

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }
    public String getSkillCode() { return skillCode; }
    public void setSkillCode(String skillCode) { this.skillCode = skillCode; }
    public String getName() { return name; }
    public void setName(String name) { this.name = name; }
    public String getTriggerText() { return triggerText; }
    public void setTriggerText(String triggerText) { this.triggerText = triggerText; }
    public String getWorkflow() { return workflow; }
    public void setWorkflow(String workflow) { this.workflow = workflow; }
    public String getConstraints() { return constraints; }
    public void setConstraints(String constraints) { this.constraints = constraints; }
    public List<String> getRequiredTools() { return requiredTools; }
    public void setRequiredTools(List<String> requiredTools) { this.requiredTools = requiredTools; }
}

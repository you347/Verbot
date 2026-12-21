package com.verbot.learning.dto;

/**
 * Reflect next_actions 单条建议动作（LA-14）。
 */
public class CallbackReflectProposalAction {

    private String title;
    private String description;

    public String getTitle() { return title; }
    public void setTitle(String title) { this.title = title; }
    public String getDescription() { return description; }
    public void setDescription(String description) { this.description = description; }
}

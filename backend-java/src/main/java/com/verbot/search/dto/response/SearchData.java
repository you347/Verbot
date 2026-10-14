package com.verbot.search.dto.response;

import java.util.List;

/**
 * 全局搜索结果，对应 {@code contracts/openapi/java-api.yaml#SearchData}（文档 14.1）。
 *
 * <p>聚合四类结果：产出 / 任务 / 历史对话 / Skill。未被搜索范围选中的类别返回空数组（不返回 null）。</p>
 */
public class SearchData {

    private List<SearchOutputItem> outputs;

    private List<SearchTaskItem> tasks;

    private List<SearchConversationItem> conversations;

    private List<SearchSkillItem> skills;

    public SearchData() {
    }

    public SearchData(List<SearchOutputItem> outputs,
                      List<SearchTaskItem> tasks,
                      List<SearchConversationItem> conversations,
                      List<SearchSkillItem> skills) {
        this.outputs = outputs;
        this.tasks = tasks;
        this.conversations = conversations;
        this.skills = skills;
    }

    public List<SearchOutputItem> getOutputs() {
        return outputs;
    }

    public void setOutputs(List<SearchOutputItem> outputs) {
        this.outputs = outputs;
    }

    public List<SearchTaskItem> getTasks() {
        return tasks;
    }

    public void setTasks(List<SearchTaskItem> tasks) {
        this.tasks = tasks;
    }

    public List<SearchConversationItem> getConversations() {
        return conversations;
    }

    public void setConversations(List<SearchConversationItem> conversations) {
        this.conversations = conversations;
    }

    public List<SearchSkillItem> getSkills() {
        return skills;
    }

    public void setSkills(List<SearchSkillItem> skills) {
        this.skills = skills;
    }
}

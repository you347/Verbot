package com.verbot.search.service;

import com.verbot.search.dto.response.SearchData;

/**
 * 搜索服务接口。
 *
 * <p>用途：全局搜索，聚合四类结果：产出 / 任务 / 历史对话 / Skill。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十四节（tag: search）；
 * 聚合来源：{@code outputs} / {@code tasks} / {@code conversation_logs} / {@code skills}。</p>
 *
 * <p>隔离约束：产出 / 任务 / 对话均强制带 {@code user_id} 过滤；Skill 为全局内置，不隔离。</p>
 */
public interface SearchService {

    /**
     * 全局搜索。
     *
     * @param keyword 搜索关键词（必填）
     * @param type    搜索范围：{@code all} 或 {@code outputs/tasks/conversations/skills}（默认 all）
     * @param page    页码（从 1 开始）
     * @param size    每类结果条数上限
     */
    SearchData search(String keyword, String type, int page, int size);
}

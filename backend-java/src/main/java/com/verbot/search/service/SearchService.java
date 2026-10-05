package com.verbot.search.service;

import org.springframework.stereotype.Service;

/**
 * 搜索模块服务（空骨架）。
 *
 * <p>用途：承载全局搜索的聚合查询逻辑。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十四节（tag: search）；
 * 聚合来源：产出 {@code outputs} / 进行中任务 {@code tasks} / 历史对话 {@code conversation_logs} /
 * Skill {@code skills}。</p>
 *
 * <p>TODO(P1)：实现 keyword 搜索与四类结果聚合；注意分页与 user_id 隔离，
 * 并使用参数化查询（禁止字符串拼接 SQL）。本文件为骨架，未包含任何方法或伪造数据。</p>
 */
@Service
public class SearchService {
}
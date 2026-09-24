package com.verbot.search.controller;

import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 搜索模块接口（空骨架）。
 *
 * <p>用途：全局搜索，聚合四类结果：产出 / 进行中任务 / 历史对话 / Skill。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十四节（tag: search）；职责见
 * {@code doc/架构决策记录.md} 五、Java 侧模块（责任：D）。</p>
 *
 * <p>契约端点清单：</p>
 * <ul>
 *   <li>GET /api/v1/search  全局搜索（关键词 + 可选分类过滤）</li>
 * </ul>
 *
 * <p>TODO(P1)：补全查询，跨 {@code outputs} / {@code tasks} / {@code conversation_logs} /
 * {@code skills} 四张表聚合；全部查询带 user_id 隔离。本文件为骨架，未含任何方法。</p>
 */
@RestController
@RequestMapping("/api/v1/search")
public class SearchController {
}
package com.verbot.conversation.controller;

import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 对话模块接口（空骨架）。
 *
 * <p>用途：Agent 历史对话查询（只读；写入侧由 Python 回调 POST /api/v1/callback/conversations 完成）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第八节（tag: conversation）；职责见
 * {@code doc/架构决策记录.md} 五、Java 侧模块（责任：D）。</p>
 *
 * <p>契约端点清单：</p>
 * <ul>
 *   <li>GET /api/v1/agents/{agent_id}/conversations  对话记录列表（分页）</li>
 * </ul>
 *
 * <p>TODO(P1)：补全只读查询，数据源为 {@code conversation_logs} 表；
 * 写入不归本模块，路径段为 snake_case（{@code agent_id}）。</p>
 */
@RestController
@RequestMapping("/api/v1/agents/{agent_id}/conversations")
public class ConversationController {
}
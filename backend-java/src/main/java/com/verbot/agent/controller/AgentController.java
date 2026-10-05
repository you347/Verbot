package com.verbot.agent.controller;

import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * Agent 模块接口（空骨架）。
 *
 * <p>用途：Agent 配置 CRUD、启停、软删除与回收站、实时状态查询（直连 Redis 读取）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第五节（tag: agent）；职责见
 * {@code doc/架构决策记录.md} 五、Java 侧模块（责任：B）。</p>
 *
 * <p>契约端点清单：</p>
 * <ul>
 *   <li>GET    /api/v1/agents                        Agent 列表</li>
 *   <li>POST   /api/v1/agents                        新建 Agent</li>
 *   <li>GET    /api/v1/agents/{agent_id}             详情</li>
 *   <li>PUT    /api/v1/agents/{agent_id}             更新</li>
 *   <li>DELETE /api/v1/agents/{agent_id}             软删除（进回收站）</li>
 *   <li>PUT    /api/v1/agents/{agent_id}/restore     从回收站恢复</li>
 *   <li>GET    /api/v1/agents/trash                  回收站列表</li>
 *   <li>POST   /api/v1/agents/{agent_id}/start       启动（下发 Python）</li>
 *   <li>POST   /api/v1/agents/{agent_id}/stop        停止（下发 Python）</li>
 *   <li>GET    /api/v1/agents/status                 实时状态（读 Redis，非 MySQL）</li>
 * </ul>
 *
 * <p>TODO(P1)：补全端点与 Service。要点：软删除写 is_deleted=1 且 expire_at=删除时间+2 天；
 * GET /agents/status 从 Redis {@code agent:status:{user_id}:{agent_id}} 读取，
 * 键由 Python 写入、Java 只读。</p>
 */
@RestController
@RequestMapping("/api/v1/agents")
public class AgentController {
}
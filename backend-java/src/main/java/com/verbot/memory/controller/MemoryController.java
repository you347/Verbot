package com.verbot.memory.controller;

import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 记忆模块接口（空骨架）。
 *
 * <p>用途：全局记忆（共享+长期）的用户侧增删改查；Agent 私有记忆只读 + 软删
 * （私有记忆的写入归 Python 直连 {@code agent_memories}）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十一节（tag: memory）；
 * 职责见 {@code doc/架构决策记录.md} 五、Java 侧模块（责任：C/D）。</p>
 *
 * <p>契约端点清单：</p>
 * <ul>
 *   <li>GET    /api/v1/memories/global                       全局记忆列表</li>
 *   <li>POST   /api/v1/memories/global                       新增全局记忆</li>
 *   <li>PUT    /api/v1/memories/global/{id}                  更新全局记忆</li>
 *   <li>DELETE /api/v1/memories/global/{id}                  软删除全局记忆</li>
 *   <li>GET    /api/v1/agents/{agent_id}/memories            Agent 私有记忆（只读）</li>
 *   <li>DELETE /api/v1/agents/{agent_id}/memories/{memory_id} 软删私有记忆</li>
 * </ul>
 *
 * <p>边界说明：私有记忆（{@code agent_memories}）的写入权限归 Python；Java 侧仅只读与软删。
 * 笔记：四象限记忆 = 共享/私有 × 长期/短期；全局长期记忆落 {@code global_memories}，
 * 全局短期记忆在 Redis（{@code session:global:{user_id}}）。</p>
 *
 * <p>TODO(P1)：补全端点与 Service，全部查询带 user_id 隔离。</p>
 */
@RestController
@RequestMapping("/api/v1/memories")
public class MemoryController {
}
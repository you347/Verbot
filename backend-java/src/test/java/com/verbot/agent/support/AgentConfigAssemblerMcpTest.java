package com.verbot.agent.support;

import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.client.dto.McpServerRefPayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.mcp.service.McpServerService;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import org.springframework.test.util.ReflectionTestUtils;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * Agent 配置装配器的 MCP 下发（2026-12-11）单元测试。
 *
 * <p>覆盖：装配时把 MCP 服务返回的「启用且已绑定」服务器写入
 * {@link AgentConfigPayload#getMcpServers()}；服务未注入时下发空列表。</p>
 */
class AgentConfigAssemblerMcpTest {

    private Agent agent() {
        Agent agent = new Agent();
        agent.setId(7L);
        agent.setUserId(3L);
        agent.setName("测试Agent");
        return agent;
    }

    @Test
    @DisplayName("装配 Agent 配置时携带已解密 MCP 服务器")
    void assembleIncludesMcpServers() {
        AgentSkillMapper toolMapper = mock(AgentSkillMapper.class);
        SkillMapper skillMapper = mock(SkillMapper.class);
        when(toolMapper.selectList(org.mockito.ArgumentMatchers.any())).thenReturn(List.of());
        AgentConfigAssembler assembler = new AgentConfigAssembler(toolMapper, skillMapper);

        McpServerService mcpServerService = mock(McpServerService.class);
        McpServerRefPayload ref = new McpServerRefPayload(
                "gitee", "stdio", "python", List.of("-m", "app.mcp.servers.gitee_server"),
                null, Map.of("GITEE_TOKEN", "plain-token"), null, List.of());
        when(mcpServerService.loadEnabledRefs(3L, 7L)).thenReturn(List.of(ref));
        ReflectionTestUtils.setField(assembler, "mcpServerService", mcpServerService);

        AgentConfigPayload payload = assembler.assemble(agent(), "alias");

        assertEquals(1, payload.getMcpServers().size());
        assertEquals("gitee", payload.getMcpServers().get(0).getName());
        assertEquals("plain-token", payload.getMcpServers().get(0).getEnv().get("GITEE_TOKEN"));
    }

    @Test
    @DisplayName("未注入 MCP 服务（单测/旧装配路径）→ 下发空列表")
    void assembleWithoutServiceReturnsEmptyList() {
        AgentSkillMapper toolMapper = mock(AgentSkillMapper.class);
        SkillMapper skillMapper = mock(SkillMapper.class);
        when(toolMapper.selectList(org.mockito.ArgumentMatchers.any())).thenReturn(List.of());
        AgentConfigAssembler assembler = new AgentConfigAssembler(toolMapper, skillMapper);

        AgentConfigPayload payload = assembler.assemble(agent(), "alias");

        assertTrue(payload.getMcpServers().isEmpty());
    }
}

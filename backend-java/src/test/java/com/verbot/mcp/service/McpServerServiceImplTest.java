package com.verbot.mcp.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.common.util.AesUtils;
import com.verbot.mcp.dto.response.McpPreset;
import com.verbot.mcp.mapper.AgentMcpServerMapper;
import com.verbot.mcp.mapper.McpServerMapper;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * MCP 服务器预设（2026-12-11）单元测试。
 *
 * <p>覆盖：内置 gitee / qqmail 预设的命令与必填凭据字段（前端「添加服务器」表单依赖）。
 * 登录态相关路径不在本测试覆盖范围（由接口冒烟验证）。</p>
 */
@ExtendWith(MockitoExtension.class)
class McpServerServiceImplTest {

    @Mock
    private McpServerMapper mcpServerMapper;
    @Mock
    private AgentMcpServerMapper agentMcpServerMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private AesUtils aesUtils;
    @Mock
    private ObjectMapper objectMapper;
    @Mock
    private PythonInternalClient pythonInternalClient;

    private McpServerServiceImpl service() {
        return new McpServerServiceImpl(mcpServerMapper, agentMcpServerMapper, agentMapper,
                aesUtils, objectMapper, pythonInternalClient);
    }

    @Test
    @DisplayName("内置预设包含 Gitee 与 QQ 邮箱，且 stdio 命令指向内置模块")
    void presetsContainBuiltinServers() {
        List<McpPreset> presets = service().presets();

        assertEquals(2, presets.size());
        McpPreset gitee = presets.stream()
                .filter(preset -> "gitee".equals(preset.getKey()))
                .findFirst().orElseThrow();
        assertEquals("stdio", gitee.getTransport());
        assertEquals("python", gitee.getCommand());
        assertTrue(gitee.getArgs().contains("app.mcp.servers.gitee_server"));
        assertTrue(gitee.getEnvFields().stream()
                .anyMatch(field -> "GITEE_TOKEN".equals(field.getKey())
                        && Boolean.TRUE.equals(field.getRequired())
                        && Boolean.TRUE.equals(field.getSecret())));

        McpPreset qqmail = presets.stream()
                .filter(preset -> "qqmail".equals(preset.getKey()))
                .findFirst().orElseThrow();
        assertEquals("python", qqmail.getCommand());
        assertTrue(qqmail.getArgs().contains("app.mcp.servers.qqmail_server"));
        assertEquals(2, qqmail.getEnvFields().size());
        assertTrue(qqmail.getEnvFields().stream()
                .anyMatch(field -> "QQMAIL_AUTH_CODE".equals(field.getKey())
                        && Boolean.TRUE.equals(field.getSecret())));
    }
}

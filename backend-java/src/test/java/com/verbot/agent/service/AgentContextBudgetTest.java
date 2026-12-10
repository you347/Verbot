package com.verbot.agent.service;

import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.dto.request.AgentCreateRequest;
import com.verbot.agent.dto.request.AgentUpdateRequest;
import com.verbot.agent.dto.response.AgentDetail;
import com.verbot.agent.dto.response.AgentListItem;
import com.verbot.agent.entity.Agent;
import org.junit.jupiter.api.Test;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 2026-12-10：Agent 级上下文预算与 AgentAvatar 字段的最小门禁。
 *
 * <p>只做 DTO/实体/契约的静态对照；真实 create/update/clear 与持久化在
 * AgentServiceImpl 测试与本地 API E2E 中覆盖。</p>
 */
class AgentContextBudgetTest {

    @Test
    void entityAndDtosCarryContextAndAvatarFields() {
        Agent agent = new Agent();
        agent.setMaxContextTokens(96000);
        agent.setAvatarType("star");
        agent.setAvatarColor("#5b9bff");
        assertEquals(96000, agent.getMaxContextTokens());
        assertEquals("star", agent.getAvatarType());
        assertEquals("#5b9bff", agent.getAvatarColor());

        AgentCreateRequest create = new AgentCreateRequest();
        create.setMaxContextTokens(128000);
        create.setAvatarType("cat");
        create.setAvatarColor("#22b8a6");
        assertEquals(128000, create.getMaxContextTokens());
        assertEquals("cat", create.getAvatarType());
        assertEquals("#22b8a6", create.getAvatarColor());

        AgentUpdateRequest update = new AgentUpdateRequest();
        update.setMaxContextTokens(0);
        update.setAvatarType("");
        update.setAvatarColor("");
        assertEquals(0, update.getMaxContextTokens());
        assertEquals("", update.getAvatarType());
        assertEquals("", update.getAvatarColor());

        AgentDetail detail = new AgentDetail();
        detail.setMaxContextTokens(64000);
        detail.setAvatarType("cloud");
        detail.setAvatarColor("#ffffff");
        assertEquals(64000, detail.getMaxContextTokens());
        assertEquals("cloud", detail.getAvatarType());

        AgentListItem item = new AgentListItem();
        item.setMaxContextTokens(32000);
        item.setAvatarType("flower");
        assertEquals(32000, item.getMaxContextTokens());
        assertEquals("flower", item.getAvatarType());

        AgentConfigPayload payload = new AgentConfigPayload();
        payload.setMaxContextTokens(256000);
        assertEquals(256000, payload.getMaxContextTokens());
    }

    @Test
    void contractsDeclareAgentContextAndAvatarFields() throws Exception {
        String yaml = Files.readString(Path.of("../contracts/openapi/java-api.yaml"));
        assertEquals(4, count(yaml, "max_context_tokens:"));
        assertEquals(4, count(yaml, "avatar_type:"));
        assertEquals(4, count(yaml, "avatar_color:"));

        String pythonContract = Files.readString(Path.of("../contracts/openapi/python-internal.yaml"));
        assertTrue(pythonContract.contains("max_context_tokens:"));
    }

    private static int count(String text, String needle) {
        int total = 0;
        int index = 0;
        while ((index = text.indexOf(needle, index)) >= 0) {
            total++;
            index += needle.length();
        }
        return total;
    }
}

package com.verbot.conversation.dto.response;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * ConversationMetadata 回放门禁（WB-3d）：conversation_logs.metadata 里的
 * clarify / clarify_resume 必须能按 snake_case 读回，供前端刷新后恢复提问板。
 */
class ConversationMetadataReplayTest {

    private final JsonMapper mapper = JsonMapper.builder()
            .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
            .build();

    @Test
    @DisplayName("clarify：cardId/resumeToken/questions 原样读回（不再被未知字段丢弃）")
    void readsClarifyMetadata() {
        String json = "{\"callback_request_id\":\"req-card-1\","
                + "\"clarify\":{\"cardId\":\"clarify-143-1\",\"round\":1,"
                + "\"resumeToken\":\"clr-143-r1-abc\","
                + "\"questions\":[{\"slot\":\"target_dir\",\"question\":\"请补充目标目录\"}],"
                + "\"status\":\"awaiting_input\"}}";

        ConversationMetadata meta = mapper.readValue(json, ConversationMetadata.class);

        assertNotNull(meta.getClarify());
        assertEquals("clarify-143-1", meta.getClarify().get("cardId"));
        assertEquals("clr-143-r1-abc", meta.getClarify().get("resumeToken"));
        assertTrue(meta.getClarify().containsKey("questions"));
    }

    @Test
    @DisplayName("clarify_resume：序列化为 snake_case，answer 元数据可回放落定")
    void serializesClarifyResumeAsSnakeCase() {
        ConversationMetadata meta = new ConversationMetadata();
        meta.setClarifyResume(Map.of("card_id", "clarify-143-1", "decision_kind", "answer"));

        String json = mapper.writeValueAsString(meta);

        assertTrue(json.contains("\"clarify_resume\""));
        assertTrue(json.contains("\"card_id\""));
        assertTrue(json.contains("\"decision_kind\""));
    }
}

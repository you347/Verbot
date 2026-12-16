package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.dto.CallbackClarifyMessageRequest;
import com.verbot.callback.dto.CallbackClarifyMessageResponse;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * clarify 卡/答案落库服务（WB-3b D7；{@code POST /api/v1/callback/clarify/messages}）。
 *
 * <p><b>为什么需要</b>：澄清卡与 Q&amp;A 目前只走 WS（{@code clarify.py:_emit} 不发
 * Java 回调），刷新即丢，P2/P5 无法回放。D7 签字口径：clarify 卡=assistant 消息
 * （{@code metadata.clarify}），答案=user 消息（{@code metadata.clarify_resume}），
 * 事件只引用 {@code message_id/长度/哈希}。</p>
 *
 * <p><b>边界（WB-3b 只做 Java 侧）</b>：</p>
 * <ul>
 *   <li>本服务不猜 clarify 语义、不生成卡/答案内容、不发 canonical 事件
 *       （{@code clarify_requested/clarify_resumed} 的生产者是 Python，WB-3d 接入）；</li>
 *   <li>响应返回 {@code message_id}，供 WB-3d emit 时引用；</li>
 *   <li>幂等：{@code request_id} 走 {@code callback_dedup}（CHAR(36)，≤36 字符），
 *       重复投递按 {@code metadata.callback_request_id} 回查首次消息 id；</li>
 *   <li>落库会改变 {@code conversation_logs} 行数与 {@code message_count}（+1），
 *       SE-6F 前端“WS 卡 + 持久化消息”去重策略须由 SE-0 确认（前置门禁，未在本卡验证）。</li>
 * </ul>
 */
@Service
public class ClarifyLogService {

    private static final Logger log = LoggerFactory.getLogger(ClarifyLogService.class);

    public static final String KIND_CARD = "card";

    public static final String KIND_ANSWER = "answer";

    private static final String ROLE_ASSISTANT = "assistant";

    private static final String ROLE_USER = "user";

    /** callback_dedup.request_id 为 CHAR(36)。 */
    private static final int REQUEST_ID_MAX_CHARS = 36;

    private static final int CARD_ID_MAX_CHARS = 64;

    private static final int CONTENT_MAX_CHARS = 20000;

    private final TaskMapper taskMapper;

    private final ConversationLogMapper conversationLogMapper;

    private final SessionMapper sessionMapper;

    private final CallbackDedupStore callbackDedupStore;

    private final ObjectMapper objectMapper;

    private final JdbcTemplate jdbcTemplate;

    public ClarifyLogService(TaskMapper taskMapper,
                             ConversationLogMapper conversationLogMapper,
                             SessionMapper sessionMapper,
                             CallbackDedupStore callbackDedupStore,
                             ObjectMapper objectMapper,
                             JdbcTemplate jdbcTemplate) {
        this.taskMapper = taskMapper;
        this.conversationLogMapper = conversationLogMapper;
        this.sessionMapper = sessionMapper;
        this.callbackDedupStore = callbackDedupStore;
        this.objectMapper = objectMapper;
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * 落库一条 clarify 卡/答案到 {@code conversation_logs}（事务内，与消息计数同提交）。
     *
     * @throws BusinessException 40001（参数/归属校验失败）
     */
    @Transactional
    public CallbackClarifyMessageResponse persist(CallbackClarifyMessageRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        boolean card = KIND_CARD.equals(trim(request.getKind()));
        if (!card && !KIND_ANSWER.equals(trim(request.getKind()))) {
            throw invalid("kind 仅支持 card / answer");
        }
        if (request.getTaskId() == null) {
            throw invalid("task_id 不能为空");
        }
        if (!StringUtils.hasText(request.getCardId())) {
            throw invalid("card_id 不能为空");
        }
        if (request.getCardId().trim().length() > CARD_ID_MAX_CHARS) {
            throw invalid("card_id 不能超过 " + CARD_ID_MAX_CHARS + " 字符");
        }
        if (!StringUtils.hasText(request.getContent())) {
            throw invalid("content 不能为空");
        }
        if (request.getContent().length() > CONTENT_MAX_CHARS) {
            throw invalid("content 不能超过 " + CONTENT_MAX_CHARS + " 字符（正文超限请走引用）");
        }
        String requestId = trim(request.getRequestId());
        if (requestId != null && requestId.length() > REQUEST_ID_MAX_CHARS) {
            throw invalid("request_id 不能超过 " + REQUEST_ID_MAX_CHARS + " 字符（callback_dedup CHAR(36)）");
        }

        Task task = taskMapper.selectById(request.getTaskId());
        if (task == null) {
            throw invalid("目标任务不存在（task_id=" + request.getTaskId() + "）");
        }
        String sessionId = task.getSessionId();
        String role = card ? ROLE_ASSISTANT : ROLE_USER;

        if (!callbackDedupStore.claim("clarify_message", requestId, task.getId())) {
            Long existing = findMessageIdByRequestId(task.getId(), requestId);
            log.info("clarify 消息重复投递（已吸收）：task_id={} kind={} 已有 message_id={}",
                    task.getId(), request.getKind(), existing);
            return new CallbackClarifyMessageResponse(existing, sessionId, role, true);
        }

        LocalDateTime now = LocalDateTime.now();
        ConversationLog row = new ConversationLog();
        row.setUserId(task.getUserId());
        row.setAgentId(task.getAgentId());
        row.setTaskId(task.getId());
        row.setSessionId(sessionId);
        row.setRole(role);
        row.setContent(request.getContent());
        row.setMetadata(buildMetadata(request, requestId, card));
        row.setCreatedAt(now);
        row.setUpdatedAt(now);
        conversationLogMapper.insert(row);
        touchSessionAfterMessage(sessionId, task.getUserId(), now);

        log.info("clarify 消息已落库：task_id={} kind={} role={} message_id={}",
                task.getId(), request.getKind(), role, row.getId());
        return new CallbackClarifyMessageResponse(row.getId(), sessionId, role, false);
    }

    /** metadata：card → {callback_request_id, clarify:{...}}；answer → {..., clarify_resume:{...}}。 */
    private String buildMetadata(CallbackClarifyMessageRequest request, String requestId, boolean card) {
        Map<String, Object> clarify = new LinkedHashMap<>();
        if (card) {
            // 卡片：Python 回传完整 metadata.clarify（camelCase，含 questions/resumeToken），
            // 直接展开到顶层，前端刷新后按同一解析器恢复提问板。
            Map<String, Object> extra = request.getMetadata();
            if (extra != null && !extra.isEmpty()) {
                clarify.putAll(extra);
            }
            clarify.putIfAbsent("cardId", request.getCardId().trim());
            if (request.getRound() != null) {
                clarify.putIfAbsent("round", request.getRound());
            }
            clarify.putIfAbsent("status", "awaiting_input");
        } else {
            clarify.put("card_id", request.getCardId().trim());
            if (request.getRound() != null) {
                clarify.put("round", request.getRound());
            }
            clarify.put("decision_kind", trim(request.getDecisionKind()));
            clarify.put("resume_token_hash", trim(request.getResumeTokenHash()));
            clarify.put("slot_keys", request.getSlotKeys());
            clarify.put("assumption_note", trim(request.getAssumptionNote()));
            if (request.getMetadata() != null && !request.getMetadata().isEmpty()) {
                clarify.put("extra_metadata", request.getMetadata());
            }
        }
        Map<String, Object> metadata = new LinkedHashMap<>();
        metadata.put("callback_request_id", requestId);
        metadata.put(card ? "clarify" : "clarify_resume", clarify);
        try {
            return objectMapper.writeValueAsString(metadata);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "clarify metadata 序列化失败");
        }
    }

    /** 重复投递回查：按 metadata.callback_request_id + task_id 找首次落库行。 */
    private Long findMessageIdByRequestId(Long taskId, String requestId) {
        if (requestId == null) {
            return null;
        }
        return jdbcTemplate.query(
                "SELECT id FROM conversation_logs"
                        + " WHERE task_id = ?"
                        + "   AND JSON_UNQUOTE(JSON_EXTRACT(metadata, '$.callback_request_id')) = ?"
                        + " ORDER BY id DESC LIMIT 1",
                rs -> rs.next() ? rs.getLong(1) : null,
                taskId, requestId);
    }

    /** 会话汇总：message_count+1 与 last_message_at（与回调落库口径一致）。 */
    private void touchSessionAfterMessage(String sessionId, Long userId, LocalDateTime now) {
        if (!StringUtils.hasText(sessionId) || userId == null) {
            return;
        }
        sessionMapper.update(null, Wrappers.<Session>lambdaUpdate()
                .eq(Session::getSessionId, sessionId)
                .eq(Session::getUserId, userId)
                .eq(Session::getIsDeleted, 0)
                .setSql("message_count = message_count + 1")
                .set(Session::getLastMessageAt, now)
                .set(Session::getUpdatedAt, now));
    }

    private static String trim(String value) {
        return value == null ? null : value.trim();
    }

    private static BusinessException invalid(String message) {
        return new BusinessException(ResultCode.PARAM_INVALID, "clarify 消息落库校验失败：" + message);
    }
}
package com.verbot.session.service;

import com.verbot.common.api.PageResult;
import com.verbot.session.dto.request.SessionPatchRequest;
import com.verbot.session.dto.response.SessionDeleteData;
import com.verbot.session.dto.response.SessionListItem;
import com.verbot.session.dto.response.SessionMessagesData;

/**
 * 会话服务（P4.5）：会话列表、改名/置顶/归档、软删、消息历史。
 *
 * <p>发送消息走 {@code SessionMessageService}（事务顺序见设计 §5.2），本接口只负责读与元数据维护。</p>
 */
public interface SessionService {

    /**
     * 会话列表：{@code pinned DESC, last_message_at DESC, session_id}。
     *
     * @param status {@code active / archived / all}，空按 {@code active}
     */
    default PageResult<SessionListItem> list(int page, int size, Long agentId, String status, String keyword) {
        return list(page, size, agentId, status, keyword, null);
    }

    /**
     * 会话列表（2026-12-11 追加项目过滤）。
     *
     * @param projectId 可选：只看某个项目下的会话
     */
    PageResult<SessionListItem> list(int page, int size, Long agentId, String status, String keyword,
                                     Long projectId);

    /** 改 title / pinned / status（至少一个），返回更新后的列表项。 */
    SessionListItem update(String sessionId, SessionPatchRequest request);

    /** 软删会话与其全部顶层 Task；重复删除幂等。 */
    SessionDeleteData delete(String sessionId);

    /** 会话消息历史：按 id 倒序取 limit+1 条、升序返回。 */
    SessionMessagesData listMessages(String sessionId, Long beforeId, int limit);
}
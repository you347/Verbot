package com.verbot.session.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.SessionCompactData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;

import cn.dev33.satoken.stp.StpUtil;

import org.springframework.stereotype.Service;

import java.util.Objects;

/**
 * 会话上下文压缩（用户手动触发「压缩当前对话」）。
 *
 * <p>职责边界：</p>
 * <ul>
 *   <li>鉴权与归属：只允许操作本人的、未软删的会话；不存在/非本人一律 40401（防枚举）；</li>
 *   <li>压缩本身在 Python：短期记忆在 Redis（{@code session:agent:...:s:{session_id}}），
 *       Java 不读那份数据，只做归属校验后转发内部接口；</li>
 *   <li>不写会话消息表：MySQL 的历史消息仍保留全量，压缩只影响模型下一轮看到的上下文。</li>
 * </ul>
 */
@Service
public class SessionCompactService {

    /** 与 Python 侧 DEFAULT_KEEP_RECENT 同口径：压缩后保留最近 4 条原文（摘要承担更早的上下文）。 */
    private static final int DEFAULT_KEEP_RECENT = 4;

    private static final int MAX_KEEP_RECENT = 50;

    private final SessionMapper sessionMapper;

    private final PythonInternalClient pythonInternalClient;

    public SessionCompactService(SessionMapper sessionMapper,
                                 PythonInternalClient pythonInternalClient) {
        this.sessionMapper = sessionMapper;
        this.pythonInternalClient = pythonInternalClient;
    }

    /**
     * 压缩指定会话的短期记忆。
     *
     * @param sessionId   会话标识
     * @param keepRecent  压缩后保留的最近原文条数（null = 默认 8）
     * @return 压缩前后 token、策略与摘要预览
     */
    public SessionCompactData compact(String sessionId, Integer keepRecent) {
        long userId = StpUtil.getLoginIdAsLong();
        Session session = sessionMapper.selectById(sessionId);
        if (session == null
                || !Objects.equals(session.getUserId(), userId)
                || (session.getIsDeleted() != null && session.getIsDeleted() == 1)) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        int keep = keepRecent == null ? DEFAULT_KEEP_RECENT : keepRecent;
        if (keep < 0 || keep > MAX_KEEP_RECENT) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "keep_recent 需在 0~" + MAX_KEEP_RECENT + " 之间");
        }
        return pythonInternalClient.compactSession(
                userId, session.getAgentId(), session.getSessionId(), keep);
    }
}

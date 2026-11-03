package com.verbot.session.service;

import com.verbot.task.dto.request.SessionMessageRequest;
import com.verbot.task.dto.response.SessionMessageData;

/**
 * 会话内发消息的统一入口（P4.5，设计 §5.2）。
 *
 * <p>所有「在聊天区发一条消息」的路径都必须走这里，由它决定是续写
 * {@code waiting_input} 的任务，还是在同一 Session 下新开一条顶层任务：</p>
 *
 * <ul>
 *   <li>同一 Session 串行化：事务内先 {@code SELECT ... FOR UPDATE}，避免并发重复建任务；</li>
 *   <li>user 消息、Task 行、Session 计数同事务提交；</li>
 *   <li>提交后才派发 Python（{@code afterCommit}），避免 assistant 回调早于 user 消息落库。</li>
 * </ul>
 */
public interface SessionMessageService {

    /**
     * 在会话里发一条消息。
     *
     * @param sessionId 会话标识（与 {@code tasks.session_id} 同值）
     * @param request   消息内容；首次创建会话时还要带 agent_id / workspace_path / command_mode
     * @return 走了哪条路（input=续写 / created=新开）以及对应任务
     */
    SessionMessageData send(String sessionId, SessionMessageRequest request);
}
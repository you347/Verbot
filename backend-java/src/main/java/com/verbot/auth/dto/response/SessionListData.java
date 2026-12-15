package com.verbot.auth.dto.response;

import java.util.List;

/**
 * 登录会话列表响应 data（{@code GET /api/v1/auth/sessions}）。
 */
public class SessionListData {

    private List<LoginSessionData> sessions;

    public SessionListData() {
    }

    public SessionListData(List<LoginSessionData> sessions) {
        this.sessions = sessions;
    }

    public List<LoginSessionData> getSessions() {
        return sessions;
    }

    public void setSessions(List<LoginSessionData> sessions) {
        this.sessions = sessions;
    }
}

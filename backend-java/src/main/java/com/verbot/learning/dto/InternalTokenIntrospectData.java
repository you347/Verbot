package com.verbot.learning.dto;

/**
 * 登录态回查结果（仅返回 active 布尔；不回显 token/用户详情）。
 */
public class InternalTokenIntrospectData {

    private boolean active;

    public InternalTokenIntrospectData() {
    }

    public InternalTokenIntrospectData(boolean active) {
        this.active = active;
    }

    public boolean isActive() { return active; }
    public void setActive(boolean active) { this.active = active; }
}

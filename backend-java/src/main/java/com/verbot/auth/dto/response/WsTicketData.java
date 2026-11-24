package com.verbot.auth.dto.response;

/**
 * WebSocket 连接 ticket 响应 data（V2-A6）。
 *
 * <p>用途：{@code POST /api/v1/ws-ticket} 成功时 {@code ApiResponse.data} 的结构。
 * 前端拿到 {@code ticket} 后只放进 WS 连接 URL 的 {@code ?ticket=} 查询参数，
 * 不得写入 localStorage/sessionStorage/console。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.WsTicketData}。</p>
 *
 * <p>安全说明：ticket 为短期一次性凭证，不与用户 JWT 等价；不得写日志。
 * Java 字段 camelCase，对外由 Jackson 全局 snake_case 映射为 {@code expires_in}。</p>
 */
public class WsTicketData {

    /** 短期一次性 ticket（HS256 JWT，scope=ws，绑定 user_id/jti/origin）。 */
    private String ticket;

    /** ticket 有效期（秒），硬上限 60。 */
    private Integer expiresIn;

    public WsTicketData() {
    }

    public WsTicketData(String ticket, Integer expiresIn) {
        this.ticket = ticket;
        this.expiresIn = expiresIn;
    }

    public String getTicket() {
        return ticket;
    }

    public void setTicket(String ticket) {
        this.ticket = ticket;
    }

    public Integer getExpiresIn() {
        return expiresIn;
    }

    public void setExpiresIn(Integer expiresIn) {
        this.expiresIn = expiresIn;
    }
}
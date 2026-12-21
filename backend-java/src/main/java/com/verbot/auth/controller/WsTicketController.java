package com.verbot.auth.controller;

import com.verbot.auth.dto.response.WsTicketData;
import com.verbot.auth.service.WsTicketService;
import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * WebSocket 短期 ticket 签发接口（V2-A6）。
 *
 * <p>端点：{@code POST /api/v1/ws-ticket}（owner-only，需用户 JWT）。</p>
 *
 * <p>用途：前端连接 WS 前先换取一个短期（≤60s）、一次性、绑定当前用户的 ticket，
 * WS URL 只带 {@code ?ticket=}，不再暴露用户 JWT。ticket 绑定申请时的 Origin（若提供），
 * Python 连接时会校验一致。</p>
 *
 * <p>鉴权：SaToken 拦截器对 {@code /api/v1/**} 统一执行 {@code checkLogin()}
 * （见 {@code SaTokenConfig}）；本控制器再解析当前用户 ID，未登录转统一业务码 40101，
 * 不把 ticket 写入日志。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code POST /api/v1/ws-ticket}；
 * {@code contracts/ws/events.md} §2；A6 卡 §4.1。</p>
 */
@RestController
@RequestMapping("/api/v1")
public class WsTicketController {

    private final WsTicketService wsTicketService;

    public WsTicketController(WsTicketService wsTicketService) {
        this.wsTicketService = wsTicketService;
    }

    /**
     * 签发当前用户的 WebSocket ticket。
     *
     * <p>请求体为空；Origin 头可选（浏览器一定携带，Java 将其写入 ticket 供 Python 复核）。
     * 响应 {@code data = {ticket, expires_in}}。</p>
     */
    @PostMapping("/ws-ticket")
    public ApiResponse<WsTicketData> issue(@RequestHeader(value = "Origin", required = false) String origin) {
        return ApiResponse.ok(wsTicketService.issueTicket(requireLoginUserId(), origin));
    }

    /**
     * 签发语音流独立短票（#2）：scope=voice_stream，仅用于 {@code /ws/voice_stream?ticket=}。
     * 与 ws-ticket 形状一致、作用域隔离，不可互换。
     */
    @PostMapping("/voice-ticket")
    public ApiResponse<WsTicketData> issueVoice(@RequestHeader(value = "Origin", required = false) String origin) {
        return ApiResponse.ok(wsTicketService.issueVoiceTicket(requireLoginUserId(), origin));
    }

    /** 取当前登录用户 ID；未登录时转统一业务码 40101（不向客户端暴露 Sa-Token 细节）。 */
    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException ex) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}
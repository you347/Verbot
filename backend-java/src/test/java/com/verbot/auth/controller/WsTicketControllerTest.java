package com.verbot.auth.controller;

import com.verbot.auth.dto.response.WsTicketData;
import com.verbot.auth.service.WsTicketService;
import com.verbot.common.api.ApiResponse;
import com.verbot.common.exception.BusinessException;

import cn.dev33.satoken.context.mock.SaTokenContextMockUtil;
import cn.dev33.satoken.stp.StpUtil;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;

import java.lang.reflect.Method;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link WsTicketController} 单测（V2-A6 · owner-only）。
 *
 * <p>覆盖：路由/方法/可选 Origin 头声明；已登录时透传当前 user_id + Origin；
 * 未登录时转统一业务码 40101（不启动 Spring、不连 DB/Redis）。</p>
 */
class WsTicketControllerTest {

    @Test
    @DisplayName("路由：POST /api/v1/ws-ticket，Origin 头可选")
    void route_and_header_contract() throws NoSuchMethodException {
        RequestMapping classMapping = WsTicketController.class.getAnnotation(RequestMapping.class);
        assertArrayEquals(new String[]{"/api/v1"}, classMapping.value());

        Method method = WsTicketController.class.getMethod("issue", String.class);
        assertArrayEquals(new String[]{"/ws-ticket"}, method.getAnnotation(PostMapping.class).value());

        RequestHeader originHeader = method.getParameters()[0].getAnnotation(RequestHeader.class);
        assertEquals("Origin", originHeader.value());
        assertFalse(originHeader.required(), "Origin 头可选：非浏览器客户端可不携带");
    }

    @Test
    @DisplayName("语音独立短票路由：POST /api/v1/voice-ticket（#2）")
    void voice_ticket_route_contract() throws NoSuchMethodException {
        Method method = WsTicketController.class.getMethod("issueVoice", String.class);
        assertArrayEquals(new String[]{"/voice-ticket"}, method.getAnnotation(PostMapping.class).value());
        RequestHeader originHeader = method.getParameters()[0].getAnnotation(RequestHeader.class);
        assertEquals("Origin", originHeader.value());
        assertFalse(originHeader.required());
    }

    @Test
    @DisplayName("语音独立短票：已登录用户透传 Origin 并调用 issueVoiceTicket")
    void voice_ticket_issues_for_current_user() {
        WsTicketService service = mock(WsTicketService.class);
        WsTicketData expected = new WsTicketData("voice-ticket-value", 60);
        when(service.issueVoiceTicket(7L, "http://localhost:5175")).thenReturn(expected);
        WsTicketController controller = new WsTicketController(service);

        try {
            SaTokenContextMockUtil.setMockContext(() -> {
                StpUtil.login(7L);
                ApiResponse<WsTicketData> response = controller.issueVoice("http://localhost:5175");
                assertEquals(200, response.getCode());
                assertSame(expected, response.getData());
                verify(service).issueVoiceTicket(7L, "http://localhost:5175");
            });
        } finally {
            SaTokenContextMockUtil.clearContext();
        }
    }

    @Test
    @DisplayName("已登录：用当前登录 user_id 签发，并透传 Origin")
    void logged_in_issues_for_current_user() {
        WsTicketService service = mock(WsTicketService.class);
        WsTicketData expected = new WsTicketData("ticket-value", 60);
        when(service.issueTicket(7L, "http://localhost:5175")).thenReturn(expected);
        WsTicketController controller = new WsTicketController(service);

        try {
            SaTokenContextMockUtil.setMockContext(() -> {
                StpUtil.login(7L);
                ApiResponse<WsTicketData> response = controller.issue("http://localhost:5175");
                assertEquals(200, response.getCode());
                assertSame(expected, response.getData());
                verify(service).issueTicket(7L, "http://localhost:5175");
            });
        } finally {
            SaTokenContextMockUtil.clearContext();
        }
    }

    @Test
    @DisplayName("未登录：拒绝并转统一业务码 40101")
    void anonymous_is_rejected() {
        WsTicketService service = mock(WsTicketService.class);
        WsTicketController controller = new WsTicketController(service);

        try {
            SaTokenContextMockUtil.setMockContext(() -> {
                BusinessException ex = assertThrows(BusinessException.class,
                        () -> controller.issue(null));
                assertEquals(40101, ex.getCode());
            });
        } finally {
            SaTokenContextMockUtil.clearContext();
        }
    }
}
package com.verbot.event.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.event.dto.EventItem;
import com.verbot.event.dto.EventPageData;
import com.verbot.event.service.EventQueryService;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;

import java.lang.reflect.Method;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link EventReadController} 单元测试（WB-3c · W-D8）。
 *
 * <p>不启动 Spring、不触发 SaToken：只验证路由注册（additive）、查询参数
 * （after/limit/types 均可选、缺省交给 service 校验）与控制器透传。
 * 归属 404 / 参数 400 由 {@link com.verbot.event.service.EventQueryServiceTest} 覆盖。</p>
 */
class EventReadControllerTest {

    @Test
    @DisplayName("类路由：@RequestMapping(\"/api/v1\")")
    void classLevelMapping() {
        RequestMapping mapping = EventReadController.class.getAnnotation(RequestMapping.class);

        assertArrayEquals(new String[]{"/api/v1"}, mapping.value());
    }

    @Test
    @DisplayName("会话端点：GET /sessions/{session_id}/events，after/limit/types 均透传")
    void sessionEventsRouteAndParams() throws NoSuchMethodException {
        Method method = EventReadController.class.getMethod("sessionEvents",
                String.class, String.class, String.class, String.class);

        assertArrayEquals(new String[]{"/sessions/{session_id}/events"},
                method.getAnnotation(GetMapping.class).value());

        assertEquals("session_id", method.getParameters()[0]
                .getAnnotation(PathVariable.class).value());

        RequestParam after = method.getParameters()[1].getAnnotation(RequestParam.class);
        assertEquals("after", after.value());
        assertEquals(false, after.required());

        RequestParam limit = method.getParameters()[2].getAnnotation(RequestParam.class);
        assertEquals("limit", limit.value());
        assertEquals(false, limit.required());

        RequestParam types = method.getParameters()[3].getAnnotation(RequestParam.class);
        assertEquals("types", types.value());
        assertEquals(false, types.required());
    }

    @Test
    @DisplayName("任务端点：GET /tasks/{task_id}/events，after/limit/types 均透传")
    void taskEventsRouteAndParams() throws NoSuchMethodException {
        Method method = EventReadController.class.getMethod("taskEvents",
                String.class, String.class, String.class, String.class);

        assertArrayEquals(new String[]{"/tasks/{task_id}/events"},
                method.getAnnotation(GetMapping.class).value());

        RequestParam after = method.getParameters()[1].getAnnotation(RequestParam.class);
        assertEquals("after", after.value());
        RequestParam limit = method.getParameters()[2].getAnnotation(RequestParam.class);
        assertEquals("limit", limit.value());
        RequestParam types = method.getParameters()[3].getAnnotation(RequestParam.class);
        assertEquals("types", types.value());
    }

    @Test
    @DisplayName("会话事件：控制器原样透传 after/limit/types，返回 200 + data")
    void sessionEvents_delegatesToService() {
        EventQueryService service = mock(EventQueryService.class);
        EventPageData expected = new EventPageData(List.of(new EventItem()), "cursor-1");
        when(service.listSessionEvents("s-1", "cursor-0", "20", "run_started"))
                .thenReturn(expected);
        EventReadController controller = new EventReadController(service);

        ApiResponse<EventPageData> response =
                controller.sessionEvents("s-1", "cursor-0", "20", "run_started");

        assertEquals(200, response.getCode());
        assertSame(expected, response.getData());
        verify(service).listSessionEvents("s-1", "cursor-0", "20", "run_started");
    }

    @Test
    @DisplayName("任务事件：缺省参数按 null 透传（默认值由 service 统一解释），返回 200 + data")
    void taskEvents_delegatesToService() {
        EventQueryService service = mock(EventQueryService.class);
        EventPageData expected = new EventPageData(List.of(), null);
        when(service.listTaskEvents("42", null, null, null)).thenReturn(expected);
        EventReadController controller = new EventReadController(service);

        ApiResponse<EventPageData> response = controller.taskEvents("42", null, null, null);

        assertEquals(200, response.getCode());
        assertSame(expected, response.getData());
        assertNull(response.getData().getNextCursor());
        verify(service).listTaskEvents("42", null, null, null);
    }
}
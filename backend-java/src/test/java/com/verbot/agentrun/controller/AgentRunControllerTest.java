package com.verbot.agentrun.controller;

import com.verbot.agentrun.dto.AgentRunItem;
import com.verbot.agentrun.dto.AgentRunListData;
import com.verbot.agentrun.dto.AgentRunStopData;
import com.verbot.agentrun.service.AgentRunControlService;
import com.verbot.agentrun.service.AgentRunQueryService;
import com.verbot.common.api.ApiResponse;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;

import java.lang.reflect.Method;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link AgentRunController} 单元测试（WB-7 + WB-9）。
 *
 * <p>不启动 Spring、不触发 SaToken：只验证路由（additive）与控制器透传；
 * 归属 404 / 参数 400 由 {@link com.verbot.agentrun.service.AgentRunQueryServiceTest}
 * 与 {@link com.verbot.agentrun.service.AgentRunControlServiceTest} 覆盖。</p>
 */
class AgentRunControllerTest {

    @Test
    @DisplayName("类路由：@RequestMapping(\"/api/v1\")，task_id 为 string path 参数")
    void routeAndPathParam() throws NoSuchMethodException {
        RequestMapping mapping = AgentRunController.class.getAnnotation(RequestMapping.class);
        assertArrayEquals(new String[]{"/api/v1"}, mapping.value());

        Method method = AgentRunController.class.getMethod("agentRuns", String.class);
        assertArrayEquals(new String[]{"/tasks/{task_id}/agent-runs"},
                method.getAnnotation(GetMapping.class).value());
        assertEquals("task_id", method.getParameters()[0]
                .getAnnotation(PathVariable.class).value());
    }

    @Test
    @DisplayName("WB-9 路由：GET /agent-runs/{agent_run_id} 与 POST /agent-runs/{agent_run_id}/stop")
    void runDetailAndStopRoutes() throws NoSuchMethodException {
        Method detail = AgentRunController.class.getMethod("agentRun", String.class);
        assertArrayEquals(new String[]{"/agent-runs/{agent_run_id}"},
                detail.getAnnotation(GetMapping.class).value());
        assertEquals("agent_run_id", detail.getParameters()[0]
                .getAnnotation(PathVariable.class).value());

        Method stop = AgentRunController.class.getMethod("stopAgentRun", String.class);
        assertArrayEquals(new String[]{"/agent-runs/{agent_run_id}/stop"},
                stop.getAnnotation(PostMapping.class).value());
        assertEquals("agent_run_id", stop.getParameters()[0]
                .getAnnotation(PathVariable.class).value());
    }

    @Test
    @DisplayName("透传：返回 service 结果且不经二次加工")
    void delegatesToService() {
        AgentRunQueryService service = mock(AgentRunQueryService.class);
        AgentRunListData data = new AgentRunListData(List.of());
        when(service.listAgentRuns("42")).thenReturn(data);

        ApiResponse<AgentRunListData> response =
                new AgentRunController(service, mock(AgentRunControlService.class)).agentRuns("42");

        assertSame(data, response.getData());
        assertEquals(200, response.getCode());
        verify(service).listAgentRuns("42");
    }

    @Test
    @DisplayName("WB-9 透传：detail 与 stop 均直接返回 service 结果")
    void delegatesDetailAndStopToServices() {
        AgentRunQueryService queryService = mock(AgentRunQueryService.class);
        AgentRunControlService controlService = mock(AgentRunControlService.class);
        AgentRunItem item = new AgentRunItem();
        item.setAgentRunId("0c832891-f5c9-4a0c-9a2b-ce895426e3ee");
        AgentRunStopData stopData = new AgentRunStopData(
                "0c832891-f5c9-4a0c-9a2b-ce895426e3ee", 10714171343L, "cancelled");
        when(queryService.getAgentRun(item.getAgentRunId())).thenReturn(item);
        when(controlService.stopAgentRun(item.getAgentRunId())).thenReturn(stopData);

        AgentRunController controller = new AgentRunController(queryService, controlService);

        assertSame(item, controller.agentRun(item.getAgentRunId()).getData());
        assertSame(stopData, controller.stopAgentRun(item.getAgentRunId()).getData());
        assertEquals(200, controller.agentRun(item.getAgentRunId()).getCode());
        assertEquals(200, controller.stopAgentRun(item.getAgentRunId()).getCode());
    }
}
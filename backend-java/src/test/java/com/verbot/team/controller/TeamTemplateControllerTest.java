package com.verbot.team.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.team.dto.request.TeamTemplateCreateRequest;
import com.verbot.team.dto.request.TeamTemplateUpdateRequest;
import com.verbot.team.dto.response.TeamTemplateDeleteData;
import com.verbot.team.dto.response.TeamTemplateDetail;
import com.verbot.team.dto.response.TeamTemplateItem;
import com.verbot.team.dto.response.TeamTemplateUseData;
import com.verbot.team.service.TeamTemplateService;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * WB-19 · 团队模板控制器单测（不启动 Spring 容器）。
 *
 * <p>覆盖卡 §3 六个 additiva 端点的透传与分页参数：POST/GET list/GET detail/PUT/
 * DELETE/POST use；错误映射由全局异常处理统一（Service 单测覆盖码值）。</p>
 */
class TeamTemplateControllerTest {

    private static TeamTemplateDetail detail(long id) {
        return new TeamTemplateDetail(id, "调研模板", "描述", "目标", 7L, 2,
                null, null, null, null);
    }

    @Test
    @DisplayName("POST /team-templates：控制器透传保存请求")
    void create_delegates() {
        TeamTemplateService service = mock(TeamTemplateService.class);
        when(service.create(any())).thenReturn(detail(9L));
        TeamTemplateCreateRequest request = new TeamTemplateCreateRequest();
        request.setTaskId(7L);
        request.setName("调研模板");

        ApiResponse<TeamTemplateDetail> response =
                new TeamTemplateController(service).create(request);

        assertEquals(200, response.getCode());
        assertEquals(9L, response.getData().getId());
        assertEquals(7L, response.getData().getSourceTaskId());
        verify(service).create(request);
    }

    @Test
    @DisplayName("GET /team-templates：透传 page/size")
    void list_delegatesPaging() {
        TeamTemplateService service = mock(TeamTemplateService.class);
        PageResult<TeamTemplateItem> page = PageResult.of(
                List.of(new TeamTemplateItem(1L, "模板", null, null, 7L, 2, null, null, null)),
                1L, 2, 10);
        when(service.list(2, 10)).thenReturn(page);

        ApiResponse<PageResult<TeamTemplateItem>> response =
                new TeamTemplateController(service).list(2, 10);

        assertEquals(200, response.getCode());
        assertEquals(1L, response.getData().getTotal());
        assertEquals(2, response.getData().getPage());
        verify(service).list(2, 10);
    }

    @Test
    @DisplayName("GET /team-templates/{id}：透传详情")
    void get_delegates() {
        TeamTemplateService service = mock(TeamTemplateService.class);
        when(service.get(9L)).thenReturn(detail(9L));

        ApiResponse<TeamTemplateDetail> response =
                new TeamTemplateController(service).get(9L);

        assertEquals(9L, response.getData().getId());
        verify(service).get(9L);
    }

    @Test
    @DisplayName("PUT /team-templates/{id}：透传更新请求")
    void update_delegates() {
        TeamTemplateService service = mock(TeamTemplateService.class);
        TeamTemplateUpdateRequest request = new TeamTemplateUpdateRequest();
        request.setName("新名字");
        when(service.update(eq(9L), any())).thenReturn(detail(9L));

        ApiResponse<TeamTemplateDetail> response =
                new TeamTemplateController(service).update(9L, request);

        assertEquals(9L, response.getData().getId());
        verify(service).update(eq(9L), any());
    }

    @Test
    @DisplayName("DELETE /team-templates/{id}：软删返回 deleted=true")
    void delete_delegates() {
        TeamTemplateService service = mock(TeamTemplateService.class);
        when(service.delete(9L)).thenReturn(new TeamTemplateDeleteData(9L, true));

        ApiResponse<TeamTemplateDeleteData> response =
                new TeamTemplateController(service).delete(9L);

        assertEquals(9L, response.getData().getId());
        assertTrue(response.getData().getDeleted());
        verify(service).delete(9L);
    }

    @Test
    @DisplayName("POST /team-templates/{id}/use：计数透传（不执行团队）")
    void use_delegates() {
        TeamTemplateService service = mock(TeamTemplateService.class);
        when(service.use(9L)).thenReturn(new TeamTemplateUseData(9L, 3, null));

        ApiResponse<TeamTemplateUseData> response =
                new TeamTemplateController(service).use(9L);

        assertEquals(3, response.getData().getUseCount());
        verify(service).use(9L);
        verify(service, org.mockito.Mockito.never()).create(any());
    }
}
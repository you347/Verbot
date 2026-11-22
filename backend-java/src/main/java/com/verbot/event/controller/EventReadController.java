package com.verbot.event.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.event.dto.EventPageData;
import com.verbot.event.service.EventQueryService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * canonical 事件只读查询端点（WB-3c · W-D8 已签口径）。
 *
 * <ul>
 *   <li>{@code GET /api/v1/tasks/{task_id}/events} 任务事件（owner-only）</li>
 *   <li>{@code GET /api/v1/sessions/{session_id}/events} 会话事件（owner-only）</li>
 * </ul>
 *
 * <p><b>鉴权</b>：{@code SaTokenConfig} 对 {@code /api/v1/**} 统一要求用户 JWT（未登录
 * 401 + 40101）；归属校验在 {@link EventQueryService} 内完成（不存在/越权/已软删统一
 * 40401，不枚举）。</p>
 *
 * <p><b>为什么参数用 String 接收</b>：{@code limit}/{@code after}/{@code task_id} 若声明为
 * int/long，Spring 绑定失败会落到全局兜底 500；本卡要求非法输入一律 400，故由
 * service 统一解析并抛 40001。</p>
 *
 * <p><b>只读</b>：不写回业务表、不新增 WS；只返回 canonical 行
 * （{@code schema_version >= 1 AND stream_seq IS NOT NULL}），legacy 行不出现。</p>
 */
@RestController
@RequestMapping("/api/v1")
public class EventReadController {

    private final EventQueryService eventQueryService;

    public EventReadController(EventQueryService eventQueryService) {
        this.eventQueryService = eventQueryService;
    }

    /**
     * 任务事件分页。
     *
     * @param taskId 任务 ID（正整数；非法 400）
     * @param after  上一页 {@code next_cursor} 原样回传；空=从头
     * @param limit  每页条数，缺省 100，1~500（越界/非法 400）
     * @param types  逗号分隔的已登记事件类型；空/缺省=全部（未登记 400）
     */
    @GetMapping("/tasks/{task_id}/events")
    public ApiResponse<EventPageData> taskEvents(
            @PathVariable("task_id") String taskId,
            @RequestParam(value = "after", required = false) String after,
            @RequestParam(value = "limit", required = false) String limit,
            @RequestParam(value = "types", required = false) String types) {
        return ApiResponse.ok(eventQueryService.listTaskEvents(taskId, after, limit, types));
    }

    /**
     * 会话事件分页。
     *
     * @param sessionId 会话标识（与 {@code tasks.session_id} 同值，1~64 字符）
     * @param after     上一页 {@code next_cursor} 原样回传；空=从头
     * @param limit     每页条数，缺省 100，1~500（越界/非法 400）
     * @param types     逗号分隔的已登记事件类型；空/缺省=全部（未登记 400）
     */
    @GetMapping("/sessions/{session_id}/events")
    public ApiResponse<EventPageData> sessionEvents(
            @PathVariable("session_id") String sessionId,
            @RequestParam(value = "after", required = false) String after,
            @RequestParam(value = "limit", required = false) String limit,
            @RequestParam(value = "types", required = false) String types) {
        return ApiResponse.ok(eventQueryService.listSessionEvents(sessionId, after, limit, types));
    }
}
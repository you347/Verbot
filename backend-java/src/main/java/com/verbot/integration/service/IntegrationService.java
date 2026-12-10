package com.verbot.integration.service;

import com.verbot.integration.dto.DispatchCreateRequest;
import com.verbot.integration.dto.DispatchItem;
import com.verbot.integration.dto.IntegrationStatusData;
import com.verbot.integration.dto.TerminalExecRequest;

import java.util.List;
import java.util.Map;

/**
 * 第二右栏集成服务：Kwey/DayMind 状态与派发、只读终端。
 *
 * <p>边界：外部服务失败不伪造成功；派发记录落 {@code integration_dispatches}，
 * 状态由 DayMind 轮询刷新，Kwey 无任务模型保持 created。</p>
 */
public interface IntegrationService {

    /** 集成状态（Python 不可用时返回全部 unreachable，不抛 503）。 */
    IntegrationStatusData status();

    /** 派发到外部生态并落库。 */
    DispatchItem dispatch(DispatchCreateRequest request);

    /** 列出派发记录（按任务过滤）；顺带刷新 DayMind 状态（节流）。 */
    List<DispatchItem> listDispatches(Long taskId);

    /** DayMind 任务快照（只读）。 */
    Map<String, Object> daymindTasks();

    /** Kwey 笔记详情（只读）。 */
    Map<String, Object> kweyNote(String path);

    /** 只读终端执行（工作区由任务解析）。 */
    Map<String, Object> terminalExec(TerminalExecRequest request);
}

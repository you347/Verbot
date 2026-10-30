package com.verbot.schedule.service;

import com.verbot.schedule.dto.ScheduledTaskCreateRequest;
import com.verbot.schedule.dto.ScheduledTaskItem;
import com.verbot.schedule.dto.ScheduledTaskUpdateRequest;

import java.util.List;

/** 定时任务服务：模板 CRUD + 到点派发。 */
public interface ScheduleService {

    /** 当前用户的定时任务（按创建时间倒序）。 */
    List<ScheduledTaskItem> list();

    ScheduledTaskItem create(ScheduledTaskCreateRequest request);

    ScheduledTaskItem update(long id, ScheduledTaskUpdateRequest request);

    void delete(long id);

    /** 立即运行一次（不影响下次计划时间）。 */
    ScheduledTaskItem runNow(long id);

    /**
     * 扫描并派发到点任务，返回本次派发数量。
     *
     * <p>由调度器每分钟调用；单次最多 20 条，避免一次积压把线程占满。</p>
     */
    int dispatchDue();
}

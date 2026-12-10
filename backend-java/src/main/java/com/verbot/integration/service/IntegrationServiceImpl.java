package com.verbot.integration.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.ServiceUnavailableException;
import com.verbot.file.service.WorkspaceFileAccess;
import com.verbot.integration.client.IntegrationPythonClient;
import com.verbot.integration.dto.DispatchCreateRequest;
import com.verbot.integration.dto.DispatchItem;
import com.verbot.integration.dto.IntegrationStatusData;
import com.verbot.integration.dto.IntegrationTargetStatus;
import com.verbot.integration.dto.TerminalExecRequest;
import com.verbot.integration.entity.IntegrationDispatch;
import com.verbot.integration.mapper.IntegrationDispatchMapper;
import com.verbot.task.entity.Task;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import tools.jackson.databind.JsonNode;

/**
 * 第二右栏集成实现。
 */
@Service
public class IntegrationServiceImpl implements IntegrationService {

    private static final Logger log = LoggerFactory.getLogger(IntegrationServiceImpl.class);

    private static final int MAX_DISPATCH_RETURNED = 100;

    private static final Set<String> TARGETS = Set.of("kwey", "daymind");

    /** DayMind 状态刷新节流（毫秒）。 */
    private static final long DAYMIND_REFRESH_INTERVAL_MS = 5000;

    private final IntegrationDispatchMapper dispatchMapper;

    private final IntegrationPythonClient pythonClient;

    private final WorkspaceFileAccess fileAccess;

    private volatile long lastDaymindRefresh = 0L;

    public IntegrationServiceImpl(IntegrationDispatchMapper dispatchMapper,
                                  IntegrationPythonClient pythonClient,
                                  WorkspaceFileAccess fileAccess) {
        this.dispatchMapper = dispatchMapper;
        this.pythonClient = pythonClient;
        this.fileAccess = fileAccess;
    }

    @Override
    public IntegrationStatusData status() {
        try {
            JsonNode data = pythonClient.status();
            return new IntegrationStatusData(
                    new IntegrationTargetStatus(true, true, "服务正常"),
                    readStatus(data.path("kwey")),
                    readStatus(data.path("daymind")),
                    data.path("kwey_base_url").isMissingNode() || data.path("kwey_base_url").isNull()
                            ? null : data.path("kwey_base_url").asText(),
                    data.path("daymind_base_url").isMissingNode() || data.path("daymind_base_url").isNull()
                            ? null : data.path("daymind_base_url").asText(),
                    data.path("checked_at").asText(""));
        } catch (ServiceUnavailableException e) {
            return IntegrationStatusData.pythonDown(e.getMessage());
        } catch (BusinessException e) {
            return IntegrationStatusData.pythonDown(e.getMessage());
        }
    }

    @Override
    public DispatchItem dispatch(DispatchCreateRequest request) {
        long userId = requireLoginUserId();
        if (request == null || request.taskId() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "缺少 task_id");
        }
        String target = request.target() == null ? "" : request.target().trim().toLowerCase();
        if (!TARGETS.contains(target)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "target 仅支持 kwey/daymind");
        }
        String title = request.title() == null ? "" : request.title().trim();
        if (title.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "标题不能为空");
        }
        if (title.length() > 80) {
            title = title.substring(0, 80);
        }
        String content = request.content() == null ? "" : request.content().trim();
        if (content.length() > 4000) {
            content = content.substring(0, 4000);
        }
        Task task = fileAccess.requireOwnedTask(request.taskId(), userId);

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("target", target);
        payload.put("title", title);
        payload.put("content", content);
        JsonNode data = pythonClient.dispatch(payload);

        String status = data.path("status").asText("failed");
        String detail = data.path("detail").asText("");
        String ref = data.path("external_ref").isNull() || data.path("external_ref").isMissingNode()
                ? null : data.path("external_ref").asText();

        IntegrationDispatch row = new IntegrationDispatch();
        row.setUserId(userId);
        row.setTaskId(task.getId());
        row.setTarget(target);
        row.setTitle(title);
        row.setExternalRef(ref);
        row.setStatus(status);
        row.setDetail(detail);
        row.setIsDeleted(0);
        dispatchMapper.insert(row);
        return toItem(row);
    }

    @Override
    public List<DispatchItem> listDispatches(Long taskId) {
        long userId = requireLoginUserId();
        LambdaQueryWrapper<IntegrationDispatch> wrapper = Wrappers.<IntegrationDispatch>lambdaQuery()
                .eq(IntegrationDispatch::getUserId, userId)
                .eq(IntegrationDispatch::getIsDeleted, 0)
                .orderByDesc(IntegrationDispatch::getCreatedAt)
                .last("LIMIT " + MAX_DISPATCH_RETURNED);
        if (taskId != null) {
            wrapper.eq(IntegrationDispatch::getTaskId, taskId);
        }
        List<IntegrationDispatch> rows = dispatchMapper.selectList(wrapper);
        refreshDaymindStatuses(rows);
        return rows.stream().map(IntegrationServiceImpl::toItem).toList();
    }

    @Override
    public Map<String, Object> daymindTasks() {
        JsonNode data = pythonClient.daymindTasks();
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("configured", data.path("configured").asBoolean(false));
        List<Map<String, Object>> tasks = new ArrayList<>();
        JsonNode items = data.path("tasks");
        if (items.isArray()) {
            for (JsonNode item : items) {
                Map<String, Object> task = new LinkedHashMap<>();
                task.put("id", item.path("id").asText(""));
                task.put("title", item.path("title").asText(""));
                task.put("date", item.path("date").asText(""));
                task.put("time", item.path("time").asText(""));
                task.put("completed", item.path("completed").asBoolean(false));
                tasks.add(task);
            }
        }
        result.put("tasks", tasks);
        if (data.has("error")) {
            result.put("error", data.path("error").asText(""));
        }
        return result;
    }

    @Override
    public Map<String, Object> kweyNote(String path) {
        if (path == null || path.isBlank()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "path 不能为空");
        }
        JsonNode data = pythonClient.kweyNote(path.trim());
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("ok", data.path("ok").asBoolean(false));
        result.put("path", data.path("path").asText(path));
        result.put("detail", data.path("detail").asText(""));
        JsonNode note = data.path("note");
        if (!note.isMissingNode() && !note.isNull()) {
            Map<String, Object> noteMap = new LinkedHashMap<>();
            noteMap.put("content", note.path("content").asText(""));
            noteMap.put("path", note.path("path").asText(""));
            result.put("note", noteMap);
        }
        return result;
    }

    @Override
    public Map<String, Object> terminalExec(TerminalExecRequest request) {
        long userId = requireLoginUserId();
        if (request == null || request.taskId() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "缺少 task_id");
        }
        String command = request.command() == null ? "" : request.command().trim();
        if (command.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "命令不能为空");
        }
        if (command.length() > 2000) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "命令过长（≤2000 字符）");
        }
        int timeout = request.timeoutS() == null ? 30 : request.timeoutS();
        timeout = Math.max(1, Math.min(120, timeout));
        Task task = fileAccess.requireOwnedTask(request.taskId(), userId);

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("command", command);
        payload.put("workspace_path", task.getWorkspacePath());
        payload.put("timeout_s", timeout);
        JsonNode data = pythonClient.terminalExec(payload);

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("ok", data.path("ok").asBoolean(false));
        result.put("exit_code", data.path("exit_code").asInt(-1));
        result.put("stdout", data.path("stdout").asText(""));
        result.put("stderr", data.path("stderr").asText(""));
        result.put("timed_out", data.path("timed_out").asBoolean(false));
        result.put("truncated", data.path("truncated").asBoolean(false));
        result.put("elapsed_ms", data.path("elapsed_ms").asInt(0));
        result.put("timeout_s", data.path("timeout_s").asInt(timeout));
        result.put("read_only", true);
        return result;
    }

    // ------------------------------------------------------------------
    // 内部
    // ------------------------------------------------------------------

    private void refreshDaymindStatuses(List<IntegrationDispatch> rows) {
        List<IntegrationDispatch> pending = rows.stream()
                .filter(row -> "daymind".equals(row.getTarget()))
                .filter(row -> "pending".equals(row.getStatus()))
                .filter(row -> row.getExternalRef() != null && !row.getExternalRef().isBlank())
                .toList();
        if (pending.isEmpty()) {
            return;
        }
        long now = System.currentTimeMillis();
        if (now - lastDaymindRefresh < DAYMIND_REFRESH_INTERVAL_MS) {
            return;
        }
        lastDaymindRefresh = now;

        Map<String, Boolean> completedById = new LinkedHashMap<>();
        try {
            JsonNode data = pythonClient.daymindTasks();
            JsonNode tasks = data.path("tasks");
            if (tasks.isArray()) {
                for (JsonNode task : tasks) {
                    completedById.put(task.path("id").asText(""),
                            task.path("completed").asBoolean(false));
                }
            }
        } catch (RuntimeException e) {
            // 外部不可达：保持 pending，不伪造完成
            log.info("DayMind 状态刷新失败（保持 pending）：{}", e.getClass().getSimpleName());
            return;
        }
        for (IntegrationDispatch row : pending) {
            String[] ids = row.getExternalRef().split(",");
            boolean allKnown = true;
            boolean allDone = true;
            for (String raw : ids) {
                String id = raw.trim();
                if (id.isEmpty()) {
                    continue;
                }
                Boolean done = completedById.get(id);
                if (done == null) {
                    allKnown = false;
                } else if (!done) {
                    allDone = false;
                }
            }
            if (allKnown && allDone) {
                row.setStatus("completed");
                row.setDetail("DayMind 任务已完成");
                row.setUpdatedAt(LocalDateTime.now());
                dispatchMapper.updateById(row);
            }
        }
    }

    private static IntegrationTargetStatus readStatus(JsonNode node) {
        return new IntegrationTargetStatus(
                node.path("configured").asBoolean(false),
                node.path("reachable").asBoolean(false),
                node.path("detail").asText(""));
    }

    private static DispatchItem toItem(IntegrationDispatch row) {
        return new DispatchItem(
                row.getId(), row.getTaskId(), row.getTarget(), row.getTitle(),
                row.getStatus(), row.getExternalRef(), row.getDetail(),
                row.getCreatedAt(), row.getUpdatedAt());
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}

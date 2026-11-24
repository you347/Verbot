package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.dto.CallbackOutputRequest;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.output.service.OutputSnapshotStore;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.WorkspacePathGuard;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * V2-A2 输出登记边界：归属、任务根/输出根、symlink，以及失败不落行/不快照/不消耗幂等键。
 */
@ExtendWith(MockitoExtension.class)
class CallbackOutputBoundaryTest {

    private static final long TASK_ID = 50L;

    private static final long USER_ID = 1L;

    private static final long AGENT_ID = 5L;

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private AgentMapper agentMapper;

    @Mock
    private OutputMapper outputMapper;

    @Mock
    private OutputSnapshotStore outputSnapshotStore;

    @Mock
    private CallbackDedupStore callbackDedupStore;

    @Mock
    private EventStore eventStore;

    @TempDir
    Path tempRoot;

    private Path workspace;

    private Path outputRoot;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Output.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    @BeforeEach
    void setUp() throws IOException {
        workspace = Files.createDirectories(tempRoot.resolve("ws"));
        outputRoot = Files.createDirectories(tempRoot.resolve("output"));
        lenient().when(callbackDedupStore.claim(any(), any(), any())).thenReturn(true);
        lenient().when(taskMapper.selectById(TASK_ID)).thenReturn(task());
        lenient().when(agentMapper.selectById(anyLong())).thenAnswer(invocation -> {
            Agent agent = new Agent();
            agent.setId(invocation.getArgument(0));
            agent.setUserId(USER_ID);
            return agent;
        });
        lenient().when(outputMapper.insert(any(Output.class))).thenAnswer(invocation -> {
            Output entity = invocation.getArgument(0);
            entity.setId(88L);
            return 1;
        });
    }

    private Task task() {
        Task task = new Task();
        task.setId(TASK_ID);
        task.setUserId(USER_ID);
        task.setAgentId(AGENT_ID);
        task.setStatus("executing");
        task.setIsDeleted(0);
        task.setWorkspacePath(workspace.toString());
        return task;
    }

    private CallbackServiceImpl service(WorkspacePathGuard guard) {
        return new CallbackServiceImpl(taskMapper, agentMapper, null, null, outputMapper,
                null, null, null, null, null, null, new ObjectMapper(), null,
                outputSnapshotStore, callbackDedupStore, null, null, eventStore, guard);
    }

    private CallbackServiceImpl service() {
        return service(new WorkspacePathGuard(List.of(), List.of(), home()));
    }

    private static Path home() {
        return Path.of(System.getProperty("user.home")).toAbsolutePath().normalize();
    }

    private CallbackOutputRequest request(String filePath, Long taskId, Long userId, Long agentId) {
        CallbackOutputRequest request = new CallbackOutputRequest();
        request.setRequestId("rid-boundary");
        request.setUserId(userId);
        request.setAgentId(agentId);
        request.setTaskId(taskId);
        request.setFileName("a.txt");
        request.setFileType("txt");
        request.setFilePath(filePath);
        return request;
    }

    private void assertRejected(BusinessException ex, int code) {
        assertEquals(code, ex.getCode());
        verify(outputMapper, never()).insert(any(Output.class));
        verify(outputSnapshotStore, never()).save(anyLong(), any());
        verify(callbackDedupStore, never()).claim(any(), any(), any());
    }

    // ---------------------------------------------------------------------
    // 归属
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("任务不存在/已删除 → 40401，不落行/不快照/不消耗幂等键")
    void taskMissingRejected() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(null);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().callbackOutput(request(workspace.resolve("a.txt").toString(),
                        TASK_ID, USER_ID, AGENT_ID)));
        assertRejected(ex, ResultCode.NOT_FOUND.getCode());
    }

    @Test
    @DisplayName("跨用户/跨 Agent 任务 → 40401，不落行")
    void foreignOwnerRejected() throws IOException {
        Path file = Files.writeString(workspace.resolve("a.txt"), "x");
        BusinessException crossUser = assertThrows(BusinessException.class,
                () -> service().callbackOutput(request(file.toString(), TASK_ID, 2L, AGENT_ID)));
        assertRejected(crossUser, ResultCode.NOT_FOUND.getCode());

        BusinessException crossAgent = assertThrows(BusinessException.class,
                () -> service().callbackOutput(request(file.toString(), TASK_ID, USER_ID, 6L)));
        assertRejected(crossAgent, ResultCode.NOT_FOUND.getCode());
    }

    // ---------------------------------------------------------------------
    // 文件根
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("文件不存在 → 40001，不落行/不快照/不消耗幂等键")
    void missingFileRejected() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().callbackOutput(request(workspace.resolve("missing.txt").toString(),
                        TASK_ID, USER_ID, AGENT_ID)));
        assertRejected(ex, ResultCode.PARAM_INVALID.getCode());
    }

    @Test
    @DisplayName("任务 workspace 之外且未配置 output 根 → 40001")
    void outsideWorkspaceRejected() throws IOException {
        Path outside = Files.writeString(tempRoot.resolve("outside.txt"), "x");
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().callbackOutput(request(outside.toString(), TASK_ID, USER_ID, AGENT_ID)));
        assertRejected(ex, ResultCode.PARAM_INVALID.getCode());
    }

    @Test
    @DisplayName("workspace 内文件 → 落行并快照；output 允许根内文件 → 落行")
    void insideAllowedRootsAccepted() throws IOException {
        Path inWs = Files.writeString(workspace.resolve("ws.txt"), "x");
        service().callbackOutput(request(inWs.toString(), TASK_ID, USER_ID, AGENT_ID));
        verify(outputMapper).insert(any(Output.class));
        verify(outputSnapshotStore).save(eq(88L), eq(inWs.toRealPath().toString()));

        Path inOut = Files.writeString(outputRoot.resolve("out.txt"), "x");
        service(new WorkspacePathGuard(List.of(), List.of(outputRoot.toString()), home()))
                .callbackOutput(request(inOut.toString(), TASK_ID, USER_ID, AGENT_ID));
        verify(outputMapper, org.mockito.Mockito.times(2)).insert(any(Output.class));
    }

    @Test
    @DisplayName("task_id 缺失：未配置 output 根 → 40001；配置后 output 根内允许")
    void tasklessOutputRules() throws IOException {
        Path inOut = Files.writeString(outputRoot.resolve("a.txt"), "x");
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().callbackOutput(request(inOut.toString(), null, USER_ID, AGENT_ID)));
        assertRejected(ex, ResultCode.PARAM_INVALID.getCode());

        service(new WorkspacePathGuard(List.of(), List.of(outputRoot.toString()), home()))
                .callbackOutput(request(inOut.toString(), null, USER_ID, AGENT_ID));
        verify(outputMapper).insert(any(Output.class));
    }

    @Test
    @DisplayName("symlink/junction 产出 → 40001（无法创建则 skip）")
    void symlinkOutputRejected() throws IOException {
        Path outside = Files.writeString(tempRoot.resolve("secret.txt"), "x");
        Path link = workspace.resolve("link.txt");
        try {
            Files.createSymbolicLink(link, outside);
        } catch (IOException | UnsupportedOperationException e) {
            org.junit.jupiter.api.Assumptions.assumeTrue(false,
                    "当前环境无法创建文件符号链接，未实测");
        }
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().callbackOutput(request(link.toString(), TASK_ID, USER_ID, AGENT_ID)));
        assertRejected(ex, ResultCode.PARAM_INVALID.getCode());
    }
}
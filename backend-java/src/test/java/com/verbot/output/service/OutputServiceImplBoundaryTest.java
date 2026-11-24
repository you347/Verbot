package com.verbot.output.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.output.dto.response.OutputDownload;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.WorkspacePathGuard;

import cn.dev33.satoken.stp.StpUtil;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;

/**
 * V2-A2 输出读取复核：owner 之外再校验绑定任务根；快照按 outputId 解析；错误不回显绝对路径。
 */
@ExtendWith(MockitoExtension.class)
class OutputServiceImplBoundaryTest {

    private static final long USER_ID = 1L;

    private static final long OUTPUT_ID = 7L;

    private static final long TASK_ID = 50L;

    @Mock
    private OutputMapper outputMapper;

    @Mock
    private OutputSnapshotStore snapshotStore;

    @Mock
    private TaskMapper taskMapper;

    @TempDir
    Path tempRoot;

    private Path workspace;

    private OutputServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Output.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    @BeforeEach
    void setUp() throws IOException {
        workspace = Files.createDirectories(tempRoot.resolve("ws"));
        service = new OutputServiceImpl(outputMapper, new ObjectMapper(), snapshotStore,
                taskMapper, new WorkspacePathGuard(List.of(), List.of(),
                        Path.of(System.getProperty("user.home"))));
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private Output output(String path, Long taskId) {
        Output output = new Output();
        output.setId(OUTPUT_ID);
        output.setUserId(USER_ID);
        output.setTaskId(taskId);
        output.setFileName("报告.txt");
        output.setFileType("txt");
        output.setFilePath(path);
        output.setIsDeleted(false);
        return output;
    }

    private Task task(String workspacePath) {
        Task task = new Task();
        task.setId(TASK_ID);
        task.setUserId(USER_ID);
        task.setAgentId(5L);
        task.setWorkspacePath(workspacePath);
        task.setIsDeleted(0);
        return task;
    }

    private void bind(Output output, Task task) {
        when(outputMapper.selectOne(any())).thenReturn(output);
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(false);
        if (task != null) {
            when(taskMapper.selectById(TASK_ID)).thenReturn(task);
        }
    }

    // ---------------------------------------------------------------------
    // 任务根
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("绑定任务：workspace 内文件可下载")
    void taskBoundInsideWorkspaceAllowed() throws IOException {
        Path file = Files.writeString(workspace.resolve("a.txt"), "OK");
        bind(output(file.toString(), TASK_ID), task(workspace.toString()));

        OutputDownload download = service.prepareDownload(OUTPUT_ID);

        assertEquals(file, download.path());
    }

    @Test
    @DisplayName("绑定任务：workspace 外文件拒绝且错误不回显绝对路径")
    void taskBoundOutsideWorkspaceRejectedWithoutPathEcho() throws IOException {
        Path outside = Files.writeString(tempRoot.resolve("secret.txt"), "SECRET");
        bind(output(outside.toString(), TASK_ID), task(workspace.toString()));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.prepareDownload(OUTPUT_ID));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertFalse(ex.getMessage().contains(tempRoot.toString()), "错误信息不得回显服务器绝对路径");
        assertFalse(ex.getMessage().contains(outside.toString()));
    }

    @Test
    @DisplayName("绑定任务：symlink 指向 workspace 内也拒绝（无法创建则 skip）")
    void taskBoundSymlinkRejected() throws IOException {
        Path target = Files.writeString(workspace.resolve("real.txt"), "x");
        Path link = workspace.resolve("link.txt");
        try {
            Files.createSymbolicLink(link, target);
        } catch (IOException | UnsupportedOperationException e) {
            org.junit.jupiter.api.Assumptions.assumeTrue(false,
                    "当前环境无法创建文件符号链接，未实测");
        }
        bind(output(link.toString(), TASK_ID), task(workspace.toString()));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.prepareDownload(OUTPUT_ID));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("绑定任务 workspace 不可用（旧行）→ 兼容读取，不扩大写入口")
    void taskWorkspaceUnusableFallsBackToLegacy() throws IOException {
        Path file = Files.writeString(tempRoot.resolve("legacy.txt"), "LEGACY");
        bind(output(file.toString(), TASK_ID), task("/nonexistent/old-workspace"));

        OutputDownload download = service.prepareDownload(OUTPUT_ID);

        assertEquals(file, download.path());
    }

    // ---------------------------------------------------------------------
    // 旧行与快照
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("无 task_id 旧行：绝对常规文件仍可读（兼容）")
    void legacyRowWithoutTaskStillReadable() throws IOException {
        Path file = Files.writeString(tempRoot.resolve("legacy-read.txt"), "OLD");
        bind(output(file.toString(), null), null);

        OutputDownload download = service.prepareDownload(OUTPUT_ID);

        assertEquals(file, download.path());
    }

    @Test
    @DisplayName("快照优先：live 路径越根也不影响按 outputId 解析的快照")
    void snapshotTrustedByOutputId() throws IOException {
        Path snapshot = Files.writeString(tempRoot.resolve("7.snap"), "SNAP");
        Path outside = Files.writeString(tempRoot.resolve("live.txt"), "LIVE");
        when(outputMapper.selectOne(any())).thenReturn(output(outside.toString(), TASK_ID));
        when(snapshotStore.exists(OUTPUT_ID)).thenReturn(true);
        when(snapshotStore.pathOf(OUTPUT_ID)).thenReturn(snapshot);

        OutputDownload download = service.prepareDownload(OUTPUT_ID);

        assertTrue(download.fromSnapshot());
        assertEquals(snapshot, download.path());
    }
}
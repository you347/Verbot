package com.verbot.task.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.PythonSnapshotCheckpoint;
import com.verbot.agent.client.dto.PythonSnapshotCounts;
import com.verbot.agent.client.dto.PythonSnapshotFile;
import com.verbot.agent.client.dto.PythonTaskSnapshotData;
import com.verbot.agent.client.dto.PythonTaskSnapshotsData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.ServiceUnavailableException;
import com.verbot.task.dto.response.ChangeCheckpointData;
import com.verbot.task.dto.response.TaskChangeSetData;
import com.verbot.task.dto.response.TaskChangesSummaryData;
import com.verbot.task.dto.response.TouchedFileData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * Wave 2 任务变更证据单测（纯 Mockito，不启 Spring / MySQL / Redis / Python）。
 *
 * <p>覆盖：owner 404、快照列表映射、快照不可用时的 task_steps 降级
 * （input_params 路径解析 / 去重 / 越界过滤）、Python 不可达 → 503 语义、
 * 详情映射与 checkpoint 404、参数校验。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskChangeEvidenceServiceImplTest {

    private static final String WORKSPACE = "C:\\ws";

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private TaskStepMapper taskStepMapper;

    @Mock
    private PythonInternalClient pythonInternalClient;

    private TaskChangeEvidenceServiceImpl service() {
        return new TaskChangeEvidenceServiceImpl(taskMapper, taskStepMapper, pythonInternalClient,
                JsonMapper.builder()
                        .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                        .build());
    }

    private static Task ownedTask(long id, long userId) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setWorkspacePath(WORKSPACE);
        task.setIsDeleted(0);
        return task;
    }

    private static TaskStep step(int order, String tool, String inputParams, String status) {
        TaskStep step = new TaskStep();
        step.setId((long) order);
        step.setTaskId(12L);
        step.setStepOrder(order);
        step.setToolUsed(tool);
        step.setInputParams(inputParams);
        step.setStatus(status);
        return step;
    }

    private static PythonTaskSnapshotsData snapshots(boolean available, boolean enabled,
                                                     String reasonCode,
                                                     List<PythonSnapshotCheckpoint> checkpoints) {
        PythonTaskSnapshotsData data = new PythonTaskSnapshotsData();
        data.setTaskId(12L);
        data.setAvailable(available);
        data.setSnapshotEnabled(enabled);
        data.setReasonCode(reasonCode);
        data.setCheckpoints(checkpoints);
        data.setTruncated(false);
        return data;
    }

    // ------------------------------------------------------------------
    // 归属
    // ------------------------------------------------------------------

    @Test
    @DisplayName("列表：任务不存在/非本人/已软删 → 40401，且不调 Python、不查步骤")
    void listChanges_notOwned_throws404() {
        when(taskMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().listChanges(1L, 12L, 20, null));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verifyNoInteractions(pythonInternalClient);
        verifyNoInteractions(taskStepMapper);
    }

    @Test
    @DisplayName("详情：任务不存在/非本人 → 40401，且不调 Python")
    void getChangeSet_notOwned_throws404() {
        when(taskMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().getChangeSet(1L, 12L, "cp_abcdefgh", null, null, null));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verifyNoInteractions(pythonInternalClient);
    }

    // ------------------------------------------------------------------
    // 快照优先
    // ------------------------------------------------------------------

    @Test
    @DisplayName("列表：快照可用 → source=snapshot，映射 checkpoint/计数/时间，diff_available=true")
    void listChanges_snapshotAvailable_mapsCheckpoints() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));

        PythonSnapshotCounts counts = new PythonSnapshotCounts();
        counts.setAdded(1);
        counts.setModified(3);
        counts.setDeleted(0);
        counts.setUnchanged(5);

        PythonSnapshotCheckpoint checkpoint = new PythonSnapshotCheckpoint();
        checkpoint.setCheckpointId("cp_abcdefgh");
        checkpoint.setTurnId("step-3");
        checkpoint.setCreatedAt("2026-12-08T10:00:00.000Z");
        checkpoint.setStatus("completed");
        checkpoint.setFileCount(4);
        checkpoint.setChangeCounts(counts);

        PythonTaskSnapshotsData python = snapshots(true, true, null, List.of(checkpoint));
        when(pythonInternalClient.listTaskSnapshots(12L, WORKSPACE, 20)).thenReturn(python);

        TaskChangesSummaryData summary = service().listChanges(1L, 12L, null, null);

        assertEquals("snapshot", summary.getSource());
        assertTrue(summary.isAvailable());
        assertTrue(summary.isDiffAvailable());
        assertTrue(summary.isSnapshotEnabled());
        assertNull(summary.getReasonCode());
        assertFalse(summary.isTruncated());
        assertEquals(1, summary.getCheckpoints().size());
        assertTrue(summary.getTouchedFiles().isEmpty());

        ChangeCheckpointData mapped = summary.getCheckpoints().get(0);
        assertEquals("cp_abcdefgh", mapped.getCheckpointId());
        assertEquals("step-3", mapped.getTurnId());
        assertTrue(mapped.isDiffAvailable());
        assertEquals(Integer.valueOf(3), mapped.getChangeCounts().getModified());
        assertEquals(LocalDateTime.of(2026, 12, 8, 10, 0), mapped.getCreatedAt());
        verify(pythonInternalClient).listTaskSnapshots(12L, WORKSPACE, 20);
        verifyNoInteractions(taskStepMapper);
    }

    @Test
    @DisplayName("列表：run_id 过滤且 manifest 无 run_id → 空列表、available=false、不降级 steps")
    void listChanges_runIdFilterWithoutManifestRunId_returnsEmpty() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));
        PythonSnapshotCheckpoint checkpoint = new PythonSnapshotCheckpoint();
        checkpoint.setCheckpointId("cp_abcdefgh");
        checkpoint.setStatus("completed");
        checkpoint.setFileCount(1);
        when(pythonInternalClient.listTaskSnapshots(eq(12L), eq(WORKSPACE), anyInt()))
                .thenReturn(snapshots(true, true, null, List.of(checkpoint)));

        TaskChangesSummaryData summary = service().listChanges(1L, 12L, 20,
                "0f8fad5b-d9cb-469f-a165-70867728950e");

        assertEquals("snapshot", summary.getSource());
        assertFalse(summary.isAvailable());
        assertFalse(summary.isDiffAvailable());
        assertEquals("no_checkpoint", summary.getReasonCode());
        assertTrue(summary.getCheckpoints().isEmpty());
        assertTrue(summary.getTouchedFiles().isEmpty());
        verifyNoInteractions(taskStepMapper);
    }

    @Test
    @DisplayName("列表：manifest 携带 run_id 时按 run 过滤并回填")
    void listChanges_runIdFilterKeepsMatchingCheckpoint() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));
        PythonSnapshotCheckpoint match = new PythonSnapshotCheckpoint();
        match.setCheckpointId("cp_aaaaaaaa");
        match.setRunId("0F8FAD5B-D9CB-469F-A165-70867728950E");
        match.setStatus("completed");
        match.setFileCount(1);
        PythonSnapshotCheckpoint other = new PythonSnapshotCheckpoint();
        other.setCheckpointId("cp_bbbbbbbb");
        other.setRunId("11111111-2222-3333-4444-555555555555");
        other.setStatus("completed");
        other.setFileCount(1);
        when(pythonInternalClient.listTaskSnapshots(eq(12L), eq(WORKSPACE), anyInt()))
                .thenReturn(snapshots(true, true, null, List.of(match, other)));

        TaskChangesSummaryData summary = service().listChanges(1L, 12L, 20,
                "0f8fad5b-d9cb-469f-a165-70867728950e");

        assertEquals("snapshot", summary.getSource());
        assertTrue(summary.isAvailable());
        assertEquals(1, summary.getCheckpoints().size());
        assertEquals("cp_aaaaaaaa", summary.getCheckpoints().get(0).getCheckpointId());
        assertEquals("0F8FAD5B-D9CB-469F-A165-70867728950E",
                summary.getCheckpoints().get(0).getRunId());
        assertEquals("0f8fad5b-d9cb-469f-a165-70867728950e",
                summary.getCheckpoints().get(0).getRunId().toLowerCase());
    }

    // ------------------------------------------------------------------
    // 降级：task_steps
    // ------------------------------------------------------------------

    @Test
    @DisplayName("降级：快照不可用 → 解析 input_params path，去重并按工作区越界过滤")
    void listChanges_snapshotUnavailable_degradesToSteps() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));
        when(pythonInternalClient.listTaskSnapshots(12L, WORKSPACE, 20))
                .thenReturn(snapshots(false, false, "snapshot_disabled", List.of()));
        when(taskStepMapper.selectList(any())).thenReturn(List.of(
                step(1, "file_write", "{\"path\":\"src/App.tsx\",\"content\":\"x\"}", "completed"),
                step(2, "file_edit", "{\"path\":\"C:\\\\ws\\\\src\\\\App.tsx\",\"old_text\":\"x\"}",
                        "completed"),
                step(3, "apply_patch", "{\"path\":\"/workspace/docs/readme.md\"}", "done"),
                step(4, "file_write", "{\"path\":\"C:\\\\other\\\\secret.txt\"}", "completed"),
                step(5, "file_write", "{\"path\":\"../escape.txt\"}", "completed"),
                step(6, "file_write", "{\"path\":\"/output/report.md\"}", "completed"),
                step(7, "file_write", "not-json", "failed")));

        TaskChangesSummaryData summary = service().listChanges(1L, 12L, null, null);

        assertEquals("steps", summary.getSource());
        assertTrue(summary.isAvailable());
        assertFalse(summary.isDiffAvailable());
        assertFalse(summary.isSnapshotEnabled());
        assertEquals("snapshot_disabled", summary.getReasonCode());
        assertTrue(summary.getCheckpoints().isEmpty());
        assertEquals(2, summary.getTouchedFiles().size());

        TouchedFileData first = summary.getTouchedFiles().get(0);
        assertEquals("src/App.tsx", first.getPath());
        assertEquals("file_write", first.getTool());
        assertEquals(Integer.valueOf(1), first.getStepOrder());
        assertEquals("completed", first.getStatus());
        assertEquals("step", first.getEvidence());

        TouchedFileData second = summary.getTouchedFiles().get(1);
        assertEquals("docs/readme.md", second.getPath());
        assertEquals("apply_patch", second.getTool());
        assertEquals(Integer.valueOf(3), second.getStepOrder());
    }

    @Test
    @DisplayName("降级：快照禁用且无写步骤 → source=none、reason=snapshot_disabled（保留更准确原因）")
    void listChanges_snapshotDisabledWithoutSteps_returnsNone() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));
        when(pythonInternalClient.listTaskSnapshots(12L, WORKSPACE, 20))
                .thenReturn(snapshots(false, false, "snapshot_disabled", List.of()));
        when(taskStepMapper.selectList(any())).thenReturn(List.of());

        TaskChangesSummaryData summary = service().listChanges(1L, 12L, null, null);

        assertEquals("none", summary.getSource());
        assertFalse(summary.isAvailable());
        assertFalse(summary.isDiffAvailable());
        assertEquals("snapshot_disabled", summary.getReasonCode());
        assertTrue(summary.getTouchedFiles().isEmpty());
    }

    @Test
    @DisplayName("降级：无快照（no_checkpoint）且无写步骤 → reason=no_write_steps")
    void listChanges_noCheckpointWithoutSteps_returnsNoWriteSteps() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));
        when(pythonInternalClient.listTaskSnapshots(12L, WORKSPACE, 20))
                .thenReturn(snapshots(false, true, "no_checkpoint", List.of()));
        when(taskStepMapper.selectList(any())).thenReturn(List.of());

        TaskChangesSummaryData summary = service().listChanges(1L, 12L, null, null);

        assertEquals("none", summary.getSource());
        assertFalse(summary.isAvailable());
        assertEquals("no_write_steps", summary.getReasonCode());
        assertTrue(summary.isSnapshotEnabled());
    }

    // ------------------------------------------------------------------
    // Python 不可达
    // ------------------------------------------------------------------

    @Test
    @DisplayName("列表：Python 快照服务不可达 → 抛出 503 语义，绝不降级伪装「无变更」")
    void listChanges_pythonUnavailable_throwsServiceUnavailable() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));
        when(pythonInternalClient.listTaskSnapshots(eq(12L), eq(WORKSPACE), anyInt()))
                .thenThrow(new ServiceUnavailableException("Python 快照服务不可用"));

        assertThrows(ServiceUnavailableException.class,
                () -> service().listChanges(1L, 12L, null, null));

        verify(taskStepMapper, never()).selectList(any());
    }

    // ------------------------------------------------------------------
    // 详情
    // ------------------------------------------------------------------

    @Test
    @DisplayName("详情：映射 files/diff/truncated，checkpoint 与文件字段一一对应")
    void getChangeSet_mapsSnapshotDetail() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));

        PythonSnapshotFile file = new PythonSnapshotFile();
        file.setPath("src/App.tsx");
        file.setChangeType("modified");
        file.setBinary(false);
        file.setBeforeSize(10L);
        file.setAfterSize(12L);
        file.setBeforeHash("before-hash");
        file.setAfterHash("after-hash");
        file.setAdditions(2);
        file.setDeletions(1);
        file.setDiff("@@ -1 +1 @@\n-a\n+b");
        file.setDiffTruncated(false);

        PythonTaskSnapshotData python = new PythonTaskSnapshotData();
        python.setTaskId(12L);
        python.setCheckpointId("cp_abcdefgh");
        python.setTurnId("step-3");
        python.setCreatedAt("2026-12-08T10:00:00.000Z");
        python.setFiles(List.of(file));
        python.setDiff("aggregate-diff");
        python.setTruncated(true);
        when(pythonInternalClient.getTaskSnapshot(12L, "cp_abcdefgh", WORKSPACE,
                "src/App.tsx", 5, 1000)).thenReturn(python);

        TaskChangeSetData data = service().getChangeSet(1L, 12L, "cp_abcdefgh",
                "src/App.tsx", 5, 1000);

        assertEquals(12L, data.getTaskId());
        assertEquals("cp_abcdefgh", data.getCheckpointId());
        assertEquals("step-3", data.getTurnId());
        assertEquals(LocalDateTime.of(2026, 12, 8, 10, 0), data.getCreatedAt());
        assertEquals("aggregate-diff", data.getDiff());
        assertTrue(data.isTruncated());
        assertEquals(1, data.getFiles().size());
        assertEquals("modified", data.getFiles().get(0).getChangeType());
        assertEquals(Long.valueOf(12L), data.getFiles().get(0).getAfterSize());
        assertEquals(Integer.valueOf(2), data.getFiles().get(0).getAdditions());
        assertEquals("@@ -1 +1 @@\n-a\n+b", data.getFiles().get(0).getDiff());
    }

    @Test
    @DisplayName("详情：checkpoint 不存在/不属于任务 → 40401")
    void getChangeSet_checkpointNotOwned_throws404() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));
        when(pythonInternalClient.getTaskSnapshot(eq(12L), eq("cp_abcdefgh"), eq(WORKSPACE),
                any(), any(), any()))
                .thenThrow(new BusinessException(ResultCode.NOT_FOUND));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().getChangeSet(1L, 12L, "cp_abcdefgh", null, null, null));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    // ------------------------------------------------------------------
    // 参数校验
    // ------------------------------------------------------------------

    @ParameterizedTest
    @ValueSource(ints = {0, 51, -1})
    @DisplayName("列表：limit 越界（1..50）→ 40001，且不查库/不调 Python")
    void listChanges_invalidLimit_throws400(int limit) {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().listChanges(1L, 12L, limit, null));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verifyNoInteractions(taskMapper);
        verifyNoInteractions(pythonInternalClient);
    }

    @Test
    @DisplayName("列表：run_id 非 UUID → 40001")
    void listChanges_invalidRunId_throws400() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().listChanges(1L, 12L, 20, "not-a-uuid"));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verifyNoInteractions(taskMapper);
    }

    @Test
    @DisplayName("列表：task_id 非正整数 → 40001")
    void listChanges_invalidTaskId_throws400() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().listChanges(1L, 0L, 20, null));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verifyNoInteractions(taskMapper);
    }

    @ParameterizedTest
    @ValueSource(ints = {-1, 11})
    @DisplayName("详情：context_lines 越界（0..10）→ 40001")
    void getChangeSet_invalidContextLines_throws400(int contextLines) {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().getChangeSet(1L, 12L, "cp_abcdefgh", null, contextLines, null));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verifyNoInteractions(taskMapper);
    }

    @ParameterizedTest
    @ValueSource(ints = {0, -1, 500001})
    @DisplayName("详情：max_chars 越界（1..500000）→ 40001")
    void getChangeSet_invalidMaxChars_throws400(int maxChars) {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().getChangeSet(1L, 12L, "cp_abcdefgh", null, null, maxChars));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verifyNoInteractions(taskMapper);
    }

    @Test
    @DisplayName("详情：checkpoint_id 前缀/长度非法 → 40001")
    void getChangeSet_invalidCheckpointId_throws400() {
        for (String bad : List.of("cp_", "xx_abcdefgh", "cp_../../etc/passwd", "cp_short")) {
            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service().getChangeSet(1L, 12L, bad, null, null, null));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        }
        verifyNoInteractions(taskMapper);
    }

    @Test
    @DisplayName("详情：绝对路径 / .. 逃逸 / 超长 path → 40001（不调 Python）")
    void getChangeSet_invalidPath_throws400() {
        for (String bad : List.of("/etc/passwd", "C:\\ws\\a.txt", "../a.txt", "a/../../b.txt")) {
            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service().getChangeSet(1L, 12L, "cp_abcdefgh", bad, null, null));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        }
        String tooLong = "a/".repeat(600);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().getChangeSet(1L, 12L, "cp_abcdefgh", tooLong, null, null));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verifyNoInteractions(taskMapper);
    }

    @Test
    @DisplayName("时间解析：Z / 偏移 / 本地 ISO 均可；非法文本置 null")
    void parseDateTime_toleratesFormats() {
        assertEquals(LocalDateTime.of(2026, 12, 8, 10, 0),
                TaskChangeEvidenceServiceImpl.parseDateTime("2026-12-08T10:00:00Z"));
        assertEquals(LocalDateTime.of(2026, 12, 8, 18, 0),
                TaskChangeEvidenceServiceImpl.parseDateTime("2026-12-08T18:00:00+08:00"));
        assertEquals(LocalDateTime.of(2026, 12, 8, 10, 0),
                TaskChangeEvidenceServiceImpl.parseDateTime("2026-12-08T10:00:00"));
        assertNull(TaskChangeEvidenceServiceImpl.parseDateTime("not-a-time"));
        assertNull(TaskChangeEvidenceServiceImpl.parseDateTime(null));
    }

    @Test
    @DisplayName("路径归一化：/workspace 别名 → 相对路径；workspace 外绝对路径 → null")
    void relativizeToWorkspace_handlesAliasesAndEscape() {
        assertEquals("docs/a.md",
                TaskChangeEvidenceServiceImpl.relativizeToWorkspace("/workspace/docs/a.md", WORKSPACE));
        assertEquals("src/App.tsx", TaskChangeEvidenceServiceImpl.relativizeToWorkspace(
                "C:\\ws\\src\\App.tsx", WORKSPACE));
        assertNull(TaskChangeEvidenceServiceImpl.relativizeToWorkspace(
                "C:\\other\\secret.txt", WORKSPACE));
        assertNull(TaskChangeEvidenceServiceImpl.relativizeToWorkspace("../escape.txt", WORKSPACE));
        assertNull(TaskChangeEvidenceServiceImpl.relativizeToWorkspace("/output/report.md", WORKSPACE));
        assertNull(TaskChangeEvidenceServiceImpl.relativizeToWorkspace("/workspace", WORKSPACE));
    }

    @Test
    @DisplayName("详情：默认参数（null）透传 Python 默认值 3 / 200000，path 空 → 聚合 Diff")
    void getChangeSet_defaultsPassedThrough() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));
        PythonTaskSnapshotData python = new PythonTaskSnapshotData();
        python.setCheckpointId("cp_abcdefgh");
        python.setFiles(List.of());
        python.setDiff("");
        when(pythonInternalClient.getTaskSnapshot(12L, "cp_abcdefgh", WORKSPACE, null, 3, 200000))
                .thenReturn(python);

        TaskChangeSetData data = service().getChangeSet(1L, 12L, "cp_abcdefgh", "  ", null, null);

        assertEquals("cp_abcdefgh", data.getCheckpointId());
        assertTrue(data.getFiles().isEmpty());
        verify(pythonInternalClient).getTaskSnapshot(12L, "cp_abcdefgh", WORKSPACE, null, 3, 200000);
    }

    @Test
    @DisplayName("列表：Python 4xx（workspace 不一致/目录不存在）→ 降级 steps 而非 503")
    void listChanges_python4xx_degradesToSteps() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L));
        when(pythonInternalClient.listTaskSnapshots(eq(12L), eq(WORKSPACE), anyInt()))
                .thenThrow(new BusinessException(ResultCode.PARAM_INVALID, "workspace 不一致"));
        when(taskStepMapper.selectList(any())).thenReturn(List.of(
                step(1, "file_write", "{\"path\":\"a.txt\"}", "completed")));

        TaskChangesSummaryData summary = service().listChanges(1L, 12L, null, null);

        assertEquals("steps", summary.getSource());
        assertTrue(summary.isAvailable());
        assertEquals("no_checkpoint", summary.getReasonCode());
        assertEquals(1, summary.getTouchedFiles().size());
    }

    @Test
    @DisplayName("列表：workspace_path 为空 → 不调 Python，直接 steps 降级")
    void listChanges_blankWorkspace_skipsPython() {
        Task task = ownedTask(12L, 1L);
        task.setWorkspacePath("  ");
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskStepMapper.selectList(any())).thenReturn(List.of(
                step(1, "file_write", "{\"path\":\"a.txt\"}", "completed")));

        TaskChangesSummaryData summary = service().listChanges(1L, 12L, null, null);

        assertEquals("steps", summary.getSource());
        assertFalse(summary.isSnapshotEnabled());
        verify(pythonInternalClient, never()).listTaskSnapshots(anyLong(), anyString(), anyInt());
    }
}
package com.verbot.output.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.output.dto.response.OutputListItem;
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
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * R-07 产出列表 {@code task_id} 服务端过滤单测。
 *
 * <p>钉住：归属校验先行（越权/不存在 40401）；过滤条件追加到 SQL；
 * 4 参旧签名保持无过滤行为（兼容旧前端）。</p>
 */
@ExtendWith(MockitoExtension.class)
class OutputListTaskFilterTest {

    private static final long USER_ID = 1L;

    @Mock
    private OutputMapper outputMapper;
    @Mock
    private OutputSnapshotStore snapshotStore;
    @Mock
    private TaskMapper taskMapper;

    private OutputServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Output.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    @BeforeEach
    void setUp() {
        service = new OutputServiceImpl(outputMapper, new ObjectMapper(), snapshotStore,
                taskMapper, WorkspacePathGuard.defaults());
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private Task ownedTask() {
        Task task = new Task();
        task.setId(50L);
        task.setUserId(USER_ID);
        task.setAgentId(5L);
        task.setStatus("done");
        task.setIsDeleted(0);
        return task;
    }

    private Output output(long id, Long taskId) {
        Output output = new Output();
        output.setId(id);
        output.setUserId(USER_ID);
        output.setAgentId(5L);
        output.setTaskId(taskId);
        output.setFileName("report.md");
        output.setFileType("md");
        output.setFilePath("/data/report.md");
        output.setIsDeleted(false);
        output.setCreatedAt(LocalDateTime.now());
        return output;
    }

    @Test
    @DisplayName("task_id 过滤：先校验归属，再追加 AND task_id 到查询")
    void list_withTaskId_filtersAfterOwnershipCheck() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask());
        when(outputMapper.selectCount(any())).thenReturn(1L);
        when(outputMapper.selectList(any())).thenReturn(List.of(output(7L, 50L)));

        PageResult<OutputListItem> page = service.list(1, 20, null, null, 50L);

        assertEquals(1L, page.getTotal());
        assertEquals(50L, page.getRecords().get(0).getTaskId());

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<Output>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(outputMapper).selectList(captor.capture());
        assertTrue(captor.getValue().getSqlSegment().contains("task_id"),
                "task_id 必须进入 SQL 过滤：" + captor.getValue().getSqlSegment());
    }

    @Test
    @DisplayName("task_id 越权/不存在：40401，不查产出列表")
    void list_foreignTask_notFound() {
        when(taskMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.list(1, 20, null, null, 999L));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(outputMapper, never()).selectList(any());
        verify(outputMapper, never()).selectCount(any());
    }

    @Test
    @DisplayName("旧 4 参签名：不触发 task 归属校验，行为保持兼容")
    void list_legacySignature_noTaskFilter() {
        when(outputMapper.selectCount(any())).thenReturn(1L);
        when(outputMapper.selectList(any())).thenReturn(List.of(output(7L, null)));

        PageResult<OutputListItem> page = service.list(1, 20, null, null);

        assertEquals(1L, page.getTotal());
        verify(taskMapper, never()).selectOne(any());
    }
}
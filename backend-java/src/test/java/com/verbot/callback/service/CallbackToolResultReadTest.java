package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.dto.CallbackToolResultReadData;
import com.verbot.callback.entity.ToolResultEvent;
import com.verbot.callback.mapper.ToolResultEventMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * CLC-R1 / R1-B 工具结果账本读取单测（纯 Mockito，不连 MySQL）。
 *
 * <p>钉住四条不变量：</p>
 * <ol>
 *   <li><b>分片正确</b>：offset/max_chars 截取与 next_offset/has_more/total_chars 一致，
 *       连续分片拼回原文无字符丢失/重复（含中文与 emoji）；</li>
 *   <li><b>归属绑定</b>：user 不匹配、任务缺失/软删、行不属于该任务一律 404，
 *       且不返回其他任务内容；</li>
 *   <li><b>截断如实</b>：账本行本身被入账上限截断时 ledger_truncated=true，不冒充全文；</li>
 *   <li><b>参数与只读</b>：越界参数 400；读取路径不写任何表。</li>
 * </ol>
 */
@ExtendWith(MockitoExtension.class)
class CallbackToolResultReadTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private ToolResultEventMapper toolResultEventMapper;

    private CallbackServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, ToolResultEvent.class);
    }

    @BeforeEach
    void setUp() {
        // 读取路径只触达 tasks / tool_result_events，其余依赖传 null
        service = new CallbackServiceImpl(
                taskMapper, null, null, null, null, null, null, null, null, null, null,
                new ObjectMapper(), null, null, null, null, toolResultEventMapper, null);
    }

    private static Task task(long id, long userId, int deleted) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setIsDeleted(deleted);
        return task;
    }

    private static ToolResultEvent row(long id, long taskId, String content,
                                       int ledgerTruncated, int sourceTruncated) {
        ToolResultEvent event = new ToolResultEvent();
        event.setId(id);
        event.setTaskId(taskId);
        event.setRunId("run-1");
        event.setStepOrder(4);
        event.setTool("file_read");
        event.setToolCallId("call_abc");
        event.setStatus("done");
        event.setContent(content);
        event.setCharCount(content == null ? 0 : content.length());
        event.setLedgerTruncated(ledgerTruncated);
        event.setSourceTruncated(sourceTruncated);
        event.setSha256(CallbackServiceImpl.sha256Hex(content));
        event.setCreatedAt(java.time.LocalDateTime.of(2026, 12, 2, 12, 0));
        return event;
    }

    private void givenOwnedTaskAndRow(ToolResultEvent event) {
        when(taskMapper.selectById(50L)).thenReturn(task(50L, 7L, 0));
        when(toolResultEventMapper.selectOne(any())).thenReturn(event);
    }

    // ---------------------- 1) 分片正确 ----------------------

    @Test
    @DisplayName("正常读取：切片、next_offset、has_more、total_chars、sha256 与整行一致")
    void read_validSliceAndMetadata() {
        String content = "0123456789";
        givenOwnedTaskAndRow(row(501L, 50L, content, 0, 0));

        CallbackToolResultReadData data = service.readToolResult(50L, 7L, 501L, 0, 5);

        assertEquals(501L, data.getResultId());
        assertEquals(50L, data.getTaskId());
        assertEquals("run-1", data.getRunId());
        assertEquals(4, data.getStepOrder());
        assertEquals("file_read", data.getTool());
        assertEquals("call_abc", data.getToolCallId());
        assertEquals("done", data.getStatus());
        assertEquals("01234", data.getContentSlice());
        assertEquals(0, data.getOffset());
        assertEquals(5, data.getNextOffset());
        assertEquals(10, data.getTotalChars());
        assertTrue(data.getHasMore());
        assertEquals(CallbackServiceImpl.sha256Hex(content), data.getSha256());
        assertFalse(data.getLedgerTruncated());
        assertFalse(data.getSourceTruncated());
    }

    @Test
    @DisplayName("分片读取：两次读取覆盖全文，无字符丢失/重复（含中文与 emoji）")
    void read_twoSlicesCoverWholeContentWithoutLossOrDuplication() {
        String content = "中文😀abc";
        givenOwnedTaskAndRow(row(501L, 50L, content, 0, 0));

        StringBuilder rebuilt = new StringBuilder();
        int offset = 0;
        int guard = 0;
        while (true) {
            CallbackToolResultReadData data = service.readToolResult(50L, 7L, 501L, offset, 3);
            rebuilt.append(data.getContentSlice());
            assertTrue(guard++ < 10, "分页必须能收敛，不能死循环");
            if (!data.getHasMore()) {
                assertNull(data.getNextOffset());
                break;
            }
            offset = data.getNextOffset();
        }

        assertEquals(content, rebuilt.toString());
        assertEquals(content.length(), rebuilt.length());
    }

    @Test
    @DisplayName("offset 超过全文：返回空切片、next_offset=null、has_more=false")
    void read_offsetBeyondEnd_returnsEmptyTail() {
        givenOwnedTaskAndRow(row(501L, 50L, "abc", 0, 0));

        CallbackToolResultReadData data = service.readToolResult(50L, 7L, 501L, 99, 8000);

        assertEquals("", data.getContentSlice());
        assertEquals(3, data.getTotalChars());
        assertFalse(data.getHasMore());
        assertNull(data.getNextOffset());
    }

    @Test
    @DisplayName("空 content：切片为空、sha256=null，不伪造成功内容")
    void read_emptyContent_shaIsNull() {
        givenOwnedTaskAndRow(row(501L, 50L, null, 0, 0));

        CallbackToolResultReadData data = service.readToolResult(50L, 7L, 501L, 0, 8000);

        assertEquals("", data.getContentSlice());
        assertEquals(0, data.getTotalChars());
        assertFalse(data.getHasMore());
        assertNull(data.getSha256());
    }

    // ---------------------- 2) 归属绑定 ----------------------

    @Test
    @DisplayName("越权 user：404，且不再查询账本行（不泄露行是否存在）")
    void read_userMismatch_returns404WithoutRowLookup() {
        when(taskMapper.selectById(50L)).thenReturn(task(50L, 7L, 0));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.readToolResult(50L, 8L, 501L, 0, 8000));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(toolResultEventMapper, never()).selectOne(any());
    }

    @Test
    @DisplayName("任务不存在 / 已软删：404")
    void read_missingOrDeletedTask_returns404() {
        when(taskMapper.selectById(50L)).thenReturn(null);
        assertEquals(ResultCode.NOT_FOUND.getCode(), assertThrows(BusinessException.class,
                () -> service.readToolResult(50L, 7L, 501L, 0, 8000)).getCode());

        when(taskMapper.selectById(50L)).thenReturn(task(50L, 7L, 1));
        assertEquals(ResultCode.NOT_FOUND.getCode(), assertThrows(BusinessException.class,
                () -> service.readToolResult(50L, 7L, 501L, 0, 8000)).getCode());

        verify(toolResultEventMapper, never()).selectOne(any());
    }

    @Test
    @DisplayName("越权 task：行不属于该 task → 404，不返回其他任务内容")
    void read_rowBelongsToOtherTask_returns404() {
        when(taskMapper.selectById(50L)).thenReturn(task(50L, 7L, 0));
        // 查询条件含 task_id：跨任务的行在库里就查不到
        when(toolResultEventMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.readToolResult(50L, 7L, 999L, 0, 8000));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    // ---------------------- 3) 截断如实 ----------------------

    @Test
    @DisplayName("截断行：ledger_truncated/source_truncated 如实透出，不把前缀冒充全文")
    void read_truncatedRow_flagsAreTruthful() {
        givenOwnedTaskAndRow(row(501L, 50L, "字".repeat(100), 1, 1));

        CallbackToolResultReadData data = service.readToolResult(50L, 7L, 501L, 0, 10);

        assertTrue(data.getLedgerTruncated());
        assertTrue(data.getSourceTruncated());
        assertEquals(10, data.getContentSlice().length());
        assertEquals(100, data.getTotalChars());
        assertTrue(data.getHasMore());
    }

    // ---------------------- 4) 参数与只读 ----------------------

    @Test
    @DisplayName("参数边界：offset<0 / max_chars=0 / max_chars=12001 / 必填为 null → 40001")
    void read_invalidParams_return400BeforeAnyDbAccess() {
        assertParamInvalid(null, 7L, 501L, 0, 8000);
        assertParamInvalid(50L, null, 501L, 0, 8000);
        assertParamInvalid(50L, 7L, null, 0, 8000);
        assertParamInvalid(50L, 7L, 501L, -1, 8000);
        assertParamInvalid(50L, 7L, 501L, 0, 0);
        assertParamInvalid(50L, 7L, 501L, 0, 12001);

        verifyNoInteractions(taskMapper, toolResultEventMapper);
    }

    @Test
    @DisplayName("max_chars 缺省 8000；上限 12000 合法")
    void read_defaultAndMaxBoundaryAccepted() {
        String content = "x".repeat(13000);
        givenOwnedTaskAndRow(row(501L, 50L, content, 0, 0));

        CallbackToolResultReadData byDefault = service.readToolResult(50L, 7L, 501L, 0, null);
        assertEquals(8000, byDefault.getContentSlice().length());
        assertEquals(8000, byDefault.getNextOffset());

        CallbackToolResultReadData byLimit = service.readToolResult(50L, 7L, 501L, 0, 12000);
        assertEquals(12000, byLimit.getContentSlice().length());
        assertEquals(12000, byLimit.getNextOffset());
    }

    @Test
    @DisplayName("只读：读取路径不新增/修改 tool_result_events、tasks 或事件")
    void read_doesNotWriteAnything() {
        givenOwnedTaskAndRow(row(501L, 50L, "abc", 0, 0));

        service.readToolResult(50L, 7L, 501L, 0, 8000);

        verify(toolResultEventMapper, never()).insert(any(ToolResultEvent.class));
        verify(toolResultEventMapper, never()).update(any(), any());
        verify(toolResultEventMapper, never()).delete(any());
        verify(taskMapper, never()).update(any(), any());
        verify(taskMapper, never()).insert(any(Task.class));
    }

    private void assertParamInvalid(Long taskId, Long userId, Long resultId,
                                    Integer offset, Integer maxChars) {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.readToolResult(taskId, userId, resultId, offset, maxChars));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }
}

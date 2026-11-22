package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.dto.CallbackToolResultRequest;
import com.verbot.callback.entity.ToolResultEvent;
import com.verbot.callback.mapper.ToolResultEventMapper;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.util.ReflectionTestUtils;

import tools.jackson.databind.ObjectMapper;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * P6/A1 工具结果入账单测（纯 Mockito，不连 MySQL；真实库用例见 {@code ToolResultLedgerRealDbTest}）。
 *
 * <p>账本的可信度建立在四条不变量上，本文件逐条钉住：</p>
 * <ol>
 *   <li><b>入库的必须是原文</b>：正文照原样落库，只在超过入账上限时截断，且截断必须留下可见
 *       痕迹（{@code ledger_truncated} + {@code char_count} 记原文总长）——不允许静默丢；</li>
 *   <li><b>坐标必须稳定可得</b>：返回值就是 Python 折叠脚注引用的行 id。重复投递
 *       （{@code request_id} 命中或唯一键冲突）都要把【已有行】的 id 如实话回去，查不到则返回
 *       {@code null}，绝不凭空造一个坐标；</li>
 *   <li><b>唯一键四列全非空</b>：{@code run_id} 缺失/超长一律落成空串——MySQL 唯一索引对 NULL
 *       不判重，留 NULL 会让结构性判重整条失效；</li>
 *   <li><b>摘要由服务端算</b>：{@code sha256} 按最终入库正文计算，客户端无从伪造。</li>
 * </ol>
 */
@ExtendWith(MockitoExtension.class)
class CallbackToolLedgerTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private ToolResultEventMapper toolResultEventMapper;
    @Mock
    private CallbackDedupStore callbackDedupStore;
    /** 重复投递要写一条 system_logs（WARN），所以账本路径也需要它非空。 */
    @Mock
    private JdbcTemplate jdbcTemplate;

    private CallbackServiceImpl service;

    /** 纯单测无 Spring 容器，需手工注册 MyBatis-Plus 的 TableInfo 以解析 lambda 列名。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, ToolResultEvent.class);
    }

    @BeforeEach
    void setUp() {
        service = newService(toolResultEventMapper);
        lenient().when(callbackDedupStore.claim(any(), any(), any())).thenReturn(true);
        lenient().when(taskMapper.selectById(anyLong())).thenReturn(existingTask());
        // 生产代码 insert 后读 event.getId()（自增回填）：单测里手工模拟
        lenient().when(toolResultEventMapper.insert(any(ToolResultEvent.class))).thenAnswer(invocation -> {
            ToolResultEvent event = invocation.getArgument(0);
            event.setId(1001L);
            return 1;
        });
    }

    private CallbackServiceImpl newService(ToolResultEventMapper mapper) {
        // 账本路径只触达 tasks / callback_dedup / tool_result_events（+ 重复投递的 system_logs）
        return new CallbackServiceImpl(
                taskMapper, null, null, null, null, null, null, null, null, null, null,
                new ObjectMapper(), jdbcTemplate, null, callbackDedupStore, null, mapper,
                new com.verbot.event.service.EventStore(jdbcTemplate));
    }

    private Task existingTask() {
        Task task = new Task();
        task.setId(50L);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setStatus("executing");
        task.setIsDeleted(0);
        return task;
    }

    private static CallbackToolResultRequest request(String content) {
        CallbackToolResultRequest request = new CallbackToolResultRequest();
        request.setRequestId("rid-a1-1");
        request.setRunId("2f1c9a10-0000-4000-8000-000000000001");
        request.setStepOrder(2);
        request.setTool("file_read");
        request.setToolCallId("call_abc");
        request.setStatus("done");
        request.setMessage("读取成功");
        request.setContent(content);
        request.setDurationMs(12);
        return request;
    }

    /** 捕获唯一一次 insert 的实体。 */
    private ToolResultEvent capturedInsert() {
        return capturedInsert(toolResultEventMapper);
    }

    private static ToolResultEvent capturedInsert(ToolResultEventMapper mapper) {
        ArgumentCaptor<ToolResultEvent> captor = ArgumentCaptor.forClass(ToolResultEvent.class);
        verify(mapper).insert(captor.capture());
        return captor.getValue();
    }

    // ---------------------- 1) 入库的是原文 ----------------------

    @Test
    @DisplayName("入账：正文字段逐项落库，返回行 id 供折叠脚注引用")
    void ledger_valid_insertsAndReturnsId() {
        Long id = service.callbackToolResult(50L, request("第1行\n第2行"));

        assertEquals(1001L, id);
        ToolResultEvent event = capturedInsert();
        assertEquals(50L, event.getTaskId().longValue());
        assertEquals("2f1c9a10-0000-4000-8000-000000000001", event.getRunId());
        assertEquals(2, event.getStepOrder().intValue());
        assertEquals("file_read", event.getTool());
        assertEquals("call_abc", event.getToolCallId());
        assertEquals("done", event.getStatus());
        assertEquals("读取成功", event.getMessage());
        assertEquals("第1行\n第2行", event.getContent());
        assertEquals(7, event.getCharCount().intValue());
        assertEquals(0, event.getLedgerTruncated().intValue());
        assertEquals(0, event.getSourceTruncated().intValue());
        assertEquals(12, event.getDurationMs().intValue());
        assertNotNull(event.getCreatedAt());
        verify(callbackDedupStore).claim(eq("tool_result"), eq("rid-a1-1"), eq(50L));
    }

    @Test
    @DisplayName("入账：sha256 由服务端按入库正文计算（契约无该字段，客户端无从伪造）")
    void ledger_sha256_isServerComputed() {
        String content = "工具原始输出：一段可自校验的正文。";
        service.callbackToolResult(50L, request(content));

        // 与服务端同一算法独立复算：读回即可校验（sha256Hex 本身由下面的已知向量钉住）
        assertEquals(CallbackServiceImpl.sha256Hex(content), capturedInsert().getSha256());
    }

    @Test
    @DisplayName("sha256Hex：小写十六进制、与标准向量一致、null 原样返回 null")
    void sha256Hex_matchesKnownVectors() {
        assertEquals("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                CallbackServiceImpl.sha256Hex(""));
        assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
                CallbackServiceImpl.sha256Hex("abc"));
        assertNull(CallbackServiceImpl.sha256Hex(null));
    }

    @Test
    @DisplayName("入账：超上限才截断，char_count 记截断前总长、ledger_truncated 留痕")
    void ledger_overlongContent_truncatesWithVisibleMark() {
        ReflectionTestUtils.setField(service, "toolLedgerMaxChars", 100);
        String content = "字".repeat(250);
        CallbackToolResultRequest request = request(content);
        request.setCharCount(content.length());

        service.callbackToolResult(50L, request);

        ToolResultEvent event = capturedInsert();
        assertEquals(100, event.getContent().length());
        assertEquals(250, event.getCharCount().intValue(), "char_count 记的是原文总长，不是入库长度");
        assertEquals(1, event.getLedgerTruncated().intValue());
        assertEquals(CallbackServiceImpl.sha256Hex(event.getContent()), event.getSha256(),
                "摘要必须对应实际入库的那一份，否则自校验会假阳性");
    }

    @Test
    @DisplayName("入账：char_count 缺失按实收兜底、声明更大时保留声明值")
    void ledger_charCount_neverUnderstates() {
        service.callbackToolResult(50L, request("12345"));
        assertEquals(5, capturedInsert().getCharCount().intValue());

        // 声明值 90 > 实收 5：说明「本条正文来自更大的结果集」，服务端不得自作主张改小
        ToolResultEventMapper other = mock(ToolResultEventMapper.class);
        when(other.insert(any(ToolResultEvent.class))).thenAnswer(invocation -> {
            ToolResultEvent event = invocation.getArgument(0);
            event.setId(2002L);
            return 1;
        });
        CallbackToolResultRequest declaredBigger = request("12345");
        declaredBigger.setCharCount(90);
        newService(other).callbackToolResult(50L, declaredBigger);

        assertEquals(90, capturedInsert(other).getCharCount().intValue());
    }

    @Test
    @DisplayName("入账：上限非正数视为不限（与 reaper 的「非正数即关闭」口径一致）")
    void ledger_maxCharsNonPositive_meansUnlimited() {
        ReflectionTestUtils.setField(service, "toolLedgerMaxChars", 0);
        String content = "字".repeat(300_000);

        service.callbackToolResult(50L, request(content));

        ToolResultEvent event = capturedInsert();
        assertEquals(300_000, event.getContent().length());
        assertEquals(0, event.getLedgerTruncated().intValue());
    }

    // ---------------------- 2) 重复投递要回已有坐标 ----------------------

    @Test
    @DisplayName("重复投递（request_id 命中）→ 不新增行，回查已有行 id 给脚注")
    void ledger_duplicateRequestId_returnsExistingId() {
        when(callbackDedupStore.claim(any(), any(), any())).thenReturn(false);
        ToolResultEvent existing = new ToolResultEvent();
        existing.setId(777L);
        when(toolResultEventMapper.selectOne(any())).thenReturn(existing);

        assertEquals(777L, service.callbackToolResult(50L, request("正文")).longValue());

        verify(toolResultEventMapper, never()).insert(any(ToolResultEvent.class));
        // 重复投递要留一条 WARN 审计（system_logs），否则运维无从发现队列在重放
        ArgumentCaptor<String> sql = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate).update(sql.capture(), any(Object.class), any(Object.class), any(Object.class));
        assertTrue(sql.getValue().contains("system_logs"), sql.getValue());
    }

    @Test
    @DisplayName("唯一键冲突（跨进程/并发重复）→ 同样回已有行 id，不抛错给 Python")
    void ledger_uniqueKeyViolation_returnsExistingId() {
        when(toolResultEventMapper.insert(any(ToolResultEvent.class)))
                .thenThrow(new DuplicateKeyException("Duplicate entry for uk_tool_result_events_call"));
        ToolResultEvent existing = new ToolResultEvent();
        existing.setId(888L);
        when(toolResultEventMapper.selectOne(any())).thenReturn(existing);

        assertEquals(888L, service.callbackToolResult(50L, request("正文")).longValue());
    }

    @Test
    @DisplayName("重复但回查不到行 → 返回 null，脚注据此写「未入账」而非编一个坐标")
    void ledger_duplicateButRowMissing_returnsNull() {
        when(toolResultEventMapper.insert(any(ToolResultEvent.class)))
                .thenThrow(new DuplicateKeyException("Duplicate entry"));
        when(toolResultEventMapper.selectOne(any())).thenReturn(null);

        assertNull(service.callbackToolResult(50L, request("正文")));
    }

    // ---------------------- 3) 唯一键四列全非空 ----------------------

    @Test
    @DisplayName("run_id 缺失 → 空串入账（NULL 会让唯一索引不判重）")
    void ledger_blankRunId_storedAsEmpty() {
        CallbackToolResultRequest request = request("正文");
        request.setRunId("   ");

        service.callbackToolResult(50L, request);

        assertEquals("", capturedInsert().getRunId());
    }

    @Test
    @DisplayName("run_id 超长 → 整体落空串，不截成 36 字符冒充真实 run")
    void ledger_overlongRunId_storedAsEmptyNotTruncated() {
        CallbackToolResultRequest request = request("正文");
        request.setRunId("r".repeat(64));

        service.callbackToolResult(50L, request);

        assertEquals("", capturedInsert().getRunId());
    }

    @Test
    @DisplayName("定长列超长 → 按字符边界截断，正文与唯一键坐标都不丢")
    void ledger_overlongVarchars_capped() {
        CallbackToolResultRequest request = request("正文");
        request.setTool("t".repeat(200));
        request.setToolCallId("c".repeat(200));
        request.setMessage("要".repeat(900));

        service.callbackToolResult(50L, request);

        ToolResultEvent event = capturedInsert();
        assertEquals(64, event.getTool().length());
        assertEquals(64, event.getToolCallId().length());
        assertEquals(512, event.getMessage().length());
        assertEquals("正文", event.getContent());
    }

    // ---------------------- 4) 校验：不合格一律不落库 ----------------------

    @Test
    @DisplayName("校验：request 空 / task_id 空 / step_order < 1 / 状态非法 / 关键列缺失 → 拒绝且不 claim")
    void ledger_invalidRequests_rejectedBeforeWrite() {
        assertThrows(BusinessException.class, () -> service.callbackToolResult(50L, null));
        assertThrows(BusinessException.class, () -> service.callbackToolResult(null, request("x")));

        CallbackToolResultRequest zeroStep = request("x");
        zeroStep.setStepOrder(0);
        assertTrue(assertThrows(BusinessException.class,
                () -> service.callbackToolResult(50L, zeroStep)).getMessage().contains("step_order"));

        CallbackToolResultRequest badStatus = request("x");
        badStatus.setStatus("pending");
        assertTrue(assertThrows(BusinessException.class,
                () -> service.callbackToolResult(50L, badStatus)).getMessage().contains("状态"));

        CallbackToolResultRequest blankTool = request("x");
        blankTool.setTool("  ");
        assertTrue(assertThrows(BusinessException.class,
                () -> service.callbackToolResult(50L, blankTool)).getMessage().contains("tool"));

        CallbackToolResultRequest blankCallId = request("x");
        blankCallId.setToolCallId("");
        assertTrue(assertThrows(BusinessException.class,
                () -> service.callbackToolResult(50L, blankCallId)).getMessage().contains("tool_call_id"));

        verify(toolResultEventMapper, never()).insert(any(ToolResultEvent.class));
        verify(callbackDedupStore, never()).claim(any(), any(), any());
    }

    @Test
    @DisplayName("校验：任务不存在 → 拒绝入账（无归属的行不可回溯，等同没入账）")
    void ledger_taskNotFound_rejected() {
        when(taskMapper.selectById(anyLong())).thenReturn(null);

        assertThrows(BusinessException.class, () -> service.callbackToolResult(50L, request("x")));

        verify(toolResultEventMapper, never()).insert(any(ToolResultEvent.class));
    }

    @Test
    @DisplayName("状态：error 与 done 同为合法入账状态（失败正文同样需要副本）")
    void ledger_errorStatus_accepted() {
        CallbackToolResultRequest request = request("Traceback ...");
        request.setStatus("error");

        service.callbackToolResult(50L, request);

        assertEquals("error", capturedInsert().getStatus());
    }

    @Test
    @DisplayName("入账是审计旁路：不推进状态机，也不写 task_steps")
    void ledger_doesNotTouchTaskState() {
        service.callbackToolResult(50L, request("正文"));

        verify(taskMapper, never()).update(any(), any());
        verify(taskMapper, never()).insert(any(Task.class));
    }

    // ---------------------- 5) 截断工具本身 ----------------------

    @Test
    @DisplayName("按字符截断不会把代理对劈成两半（孤立代理项 utf8mb4 无法编码）")
    void truncate_neverSplitsSurrogatePair() {
        // "😀" 占两个 char：切点落在低位代理之前时必须前退一位
        String value = "ab😀cd";
        String cut4 = CallbackServiceImpl.truncateAtCharBoundary(value, 4);
        assertEquals("ab😀", cut4);
        assertTrue(Character.isSurrogatePair(cut4.charAt(2), cut4.charAt(3)));
        assertEquals("ab😀c", CallbackServiceImpl.truncateAtCharBoundary(value, 5));
        assertEquals(value, CallbackServiceImpl.truncateAtCharBoundary(value, 99));
        assertNull(CallbackServiceImpl.truncateAtCharBoundary(null, 3));
    }
}

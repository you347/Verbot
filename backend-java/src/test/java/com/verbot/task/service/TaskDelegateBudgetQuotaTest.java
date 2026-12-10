package com.verbot.task.service;

import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.task.dto.request.InternalDelegateRequest;
import com.verbot.task.dto.response.InternalDelegateData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * WB-13 单测：delegate 子预算 ≤ 父剩余预算 + 配额拒绝矩阵（不触真实 DB）。
 *
 * <p>覆盖 V-1/V-3：budget 超父剩余拒绝、父预算耗尽拒绝、未传 budget 时按父剩余封顶、
 * 显式 budget 保留、children_limit/agent_busy/depth_limit/timeout_exhausted 的
 * reason_code；并断言拒绝路径不进入事务建行（{@code prepareDelegate} 不被调用）。</p>
 *
 * <p>真实 DB 行为由既有 {@code TaskDelegateRealDbTest} 覆盖；本类只锁定可离线回归的
 * 规则分支，不依赖 MySQL。</p>
 */
class TaskDelegateBudgetQuotaTest {

    private static final long PARENT_ID = 5001L;
    private static final long AGENT_ID = 9001L;
    private static final long USER_ID = 7L;

    private TaskDelegateService service;
    private TaskMapper taskMapper;
    private AgentMapper agentMapper;
    private TaskMandateService mandateService;
    private TaskWriteTxService writeTxService;

    /** 父已消耗 token（默认 400）。 */
    private long consumedTokens = 400L;

    /** 父下既有子任务数（children_limit 用）。 */
    private long childCount = 0L;

    /** 父下已分配子预算之和（WB-13 分配口径）。 */
    private long allocatedChildTokens = 0L;

    /** 同一 Agent 在该父下的活跃子任务数（agent_busy 用）。 */
    private long activeChildrenOfAgent = 0L;

    @BeforeEach
    void setUp() {
        taskMapper = mock(TaskMapper.class);
        agentMapper = mock(AgentMapper.class);
        mandateService = mock(TaskMandateService.class);
        writeTxService = mock(TaskWriteTxService.class);
        AgentConfigAssembler assembler = mock(AgentConfigAssembler.class);
        when(assembler.assemble(any(), any(), any())).thenReturn(new AgentConfigPayload());

        when(taskMapper.selectOne(any())).thenReturn(parentTask());
        when(agentMapper.selectOne(any())).thenReturn(childAgent());
        when(mandateService.findByTaskId(PARENT_ID)).thenReturn(
                new TaskMandateService.Mandate(
                        11L, Map.of("allowed_tools", List.of("file_read")), "pv-wb13", null));
        when(mandateService.loadBoundToolCodes(AGENT_ID)).thenReturn(List.of("file_read"));

        JdbcTemplate jdbc = new JdbcTemplate() {
            @Override
            public <T> T queryForObject(String sql, Class<T> requiredType, Object... args) {
                return requiredType.cast(Long.valueOf(answer(sql)));
            }
        };
        service = new TaskDelegateService(
                taskMapper, agentMapper, mock(ApiKeyMapper.class), mandateService,
                writeTxService, assembler, jdbc);
    }

    private long answer(String sql) {
        if (sql.contains("llm_usage")) {
            return consumedTokens;
        }
        if (sql.contains("SUM(token_budget)")) {
            return allocatedChildTokens;
        }
        if (sql.contains("status IN")) {
            return activeChildrenOfAgent;
        }
        if (sql.contains("COUNT(*) FROM tasks WHERE parent_task_id")) {
            return childCount;
        }
        return 1L; // 父任务行存在
    }

    private Task parentTask() {
        Task parent = new Task();
        parent.setId(PARENT_ID);
        parent.setUserId(USER_ID);
        parent.setSessionId("sess-wb13");
        parent.setWorkspacePath("/tmp/ws");
        parent.setStatus("executing");
        parent.setStartedAt(LocalDateTime.now().minusSeconds(30));
        parent.setTokenBudget(1000);
        parent.setIsDeleted(0);
        return parent;
    }

    private Agent childAgent() {
        Agent agent = new Agent();
        agent.setId(AGENT_ID);
        agent.setUserId(USER_ID);
        agent.setName("子Agent");
        agent.setIsDeleted(false);
        return agent;
    }

    private InternalDelegateRequest request(Integer budget) {
        InternalDelegateRequest request = new InternalDelegateRequest();
        request.setAgentId(AGENT_ID);
        request.setDescription("调研 X");
        request.setBudget(budget);
        return request;
    }

    private void stubPreparation() {
        when(writeTxService.prepareDelegate(any(), anyLong(), any(), any(), any(Integer.class)))
                .thenReturn(new TaskWriteTxService.DelegatePreparation(9001L, "run-9001", 11L, "pv-wb13"));
    }

    @Test
    @DisplayName("V-1：子 budget 超过父剩余预算 → budget_exhausted，且不建子任务")
    void budgetExceedsParentRemaining_rejected() {
        consumedTokens = 900; // 剩余 100
        InternalDelegateData data = service.delegate(PARENT_ID, request(200));

        assertFalse(data.isAccepted());
        assertEquals(TaskDelegateService.REASON_BUDGET_EXHAUSTED, data.getReasonCode());
        assertTrue(data.getReason().contains("100"));
        verify(writeTxService, never())
                .prepareDelegate(any(), anyLong(), any(), any(), any(Integer.class));
    }

    @Test
    @DisplayName("V-1：父预算已耗尽（剩余 0）→ 即使未传 budget 也拒绝")
    void parentBudgetExhausted_rejectedWithoutRequest() {
        consumedTokens = 1000;
        InternalDelegateData data = service.delegate(PARENT_ID, request(null));

        assertFalse(data.isAccepted());
        assertEquals(TaskDelegateService.REASON_BUDGET_EXHAUSTED, data.getReasonCode());
    }

    @Test
    @DisplayName("V-1：未传 budget → 子 task.token_budget 默认=父剩余（1000-400=600）")
    void omittedBudget_defaultsToParentRemaining() {
        stubPreparation();
        InternalDelegateData data = service.delegate(PARENT_ID, request(null));

        assertTrue(data.isAccepted());
        assertEquals(600, data.getBudget());
        CapturedChild captured = capturedChild();
        assertEquals(600, captured.task.getTokenBudget());
        assertEquals(PARENT_ID, captured.task.getParentTaskId());
        assertEquals(AGENT_ID, captured.task.getAgentId());
    }

    @Test
    @DisplayName("V-1：父剩余扣除已分配子预算（首版不回收）→ 再派发被拒")
    void allocatedChildBudgets_reduceParentRemaining() {
        consumedTokens = 200;
        allocatedChildTokens = 500; // 已派发子预算 500，剩余 300
        InternalDelegateData overflow = service.delegate(PARENT_ID, request(400));
        assertFalse(overflow.isAccepted());
        assertEquals(TaskDelegateService.REASON_BUDGET_EXHAUSTED, overflow.getReasonCode());

        stubPreparation();
        InternalDelegateData data = service.delegate(PARENT_ID, request(null));
        assertTrue(data.isAccepted());
        assertEquals(300, data.getBudget(), "未传 budget 时只按剩余 300 分配");
        assertEquals(300, capturedChild().task.getTokenBudget());
    }

    @Test
    @DisplayName("V-1：显式 budget ≤ 父剩余 → 原样写入子 task.token_budget")
    void explicitBudgetWithinRemaining_kept() {
        stubPreparation();
        InternalDelegateData data = service.delegate(PARENT_ID, request(250));

        assertTrue(data.isAccepted());
        assertEquals(250, data.getBudget());
        assertEquals(250, capturedChild().task.getTokenBudget());
    }

    @Test
    @DisplayName("V-3：第 5 个子任务 → children_limit")
    void childrenLimit_rejected() {
        childCount = 4;
        InternalDelegateData data = service.delegate(PARENT_ID, request(null));

        assertFalse(data.isAccepted());
        assertEquals(TaskDelegateService.REASON_CHILDREN_LIMIT, data.getReasonCode());
    }

    @Test
    @DisplayName("V-3：同一 Agent 已有活跃子任务 → agent_busy")
    void agentBusy_rejected() {
        activeChildrenOfAgent = 1;
        InternalDelegateData data = service.delegate(PARENT_ID, request(null));

        assertFalse(data.isAccepted());
        assertEquals(TaskDelegateService.REASON_AGENT_BUSY, data.getReasonCode());
    }

    @Test
    @DisplayName("V-3：父本身是子任务（嵌套 >2）→ depth_limit")
    void depthLimit_rejected() {
        Task parent = parentTask();
        parent.setParentTaskId(1L);
        when(taskMapper.selectOne(any())).thenReturn(parent);

        InternalDelegateData data = service.delegate(PARENT_ID, request(null));

        assertFalse(data.isAccepted());
        assertEquals(TaskDelegateService.REASON_DEPTH_LIMIT, data.getReasonCode());
    }

    @Test
    @DisplayName("V-3：父任务已运行超过 1800s → timeout_exhausted")
    void parentTimeout_rejected() {
        Task parent = parentTask();
        parent.setStartedAt(LocalDateTime.now().minusSeconds(2000));
        when(taskMapper.selectOne(any())).thenReturn(parent);

        InternalDelegateData data = service.delegate(PARENT_ID, request(null));

        assertFalse(data.isAccepted());
        assertEquals(TaskDelegateService.REASON_TIMEOUT_EXHAUSTED, data.getReasonCode());
        assertEquals(1800L, TaskDelegateService.MAX_PARENT_TIMEOUT_SECONDS);
    }

    @Test
    @DisplayName("V-1：budget=0/负数 → invalid_request（不进入预算/事务）")
    void nonPositiveBudget_rejected() {
        InternalDelegateData data = service.delegate(PARENT_ID, request(0));

        assertFalse(data.isAccepted());
        assertEquals(TaskDelegateService.REASON_INVALID_REQUEST, data.getReasonCode());
    }

    /** 从 mock 调用中取回传给 prepareDelegate 的子任务行。 */
    private CapturedChild capturedChild() {
        org.mockito.ArgumentCaptor<Task> captor =
                org.mockito.ArgumentCaptor.forClass(Task.class);
        verify(writeTxService).prepareDelegate(any(), anyLong(), captor.capture(), any(),
                any(Integer.class));
        return new CapturedChild(captor.getValue());
    }

    private record CapturedChild(Task task) {
    }
}
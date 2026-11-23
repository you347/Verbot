package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.event.service.EventStore;
import com.verbot.task.dto.DelegateWriteScope;
import com.verbot.task.dto.request.InternalDelegateRequest;
import com.verbot.task.dto.response.InternalDelegateData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.test.context.junit.jupiter.SpringJUnitConfig;
import org.springframework.transaction.annotation.EnableTransactionManagement;
import org.springframework.transaction.support.TransactionTemplate;

import tools.jackson.databind.ObjectMapper;

import javax.sql.DataSource;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * WB-8 验收（真实 MySQL 3307，可控事务）：delegate 创建 child task/run/mandate、
 * {@code agent_run_id=run_id}、工具交集只收紧，以及拒绝矩阵「不落半套数据」。
 *
 * <p>夹具：插入带唯一 id 的父任务行 + 显式收窄的父 Mandate；子 Agent 取 dev 库既有
 * {@code agent_configs}（含 agent_skills）。用例结束按 task_id 逆序清理
 * {@code task_events/task_runs/task_mandates/tasks}，不触碰既有业务数据。</p>
 *
 * <p>连不上 MySQL 时以 JUnit Assumption 跳过（报告如实记「未实测」，不用 H2 冒充）。</p>
 */
@SpringJUnitConfig(TaskDelegateRealDbTest.DelegateDbConfig.class)
class TaskDelegateRealDbTest {

    private static final AtomicInteger ID_SEQ = new AtomicInteger();

    static {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);
        TableInfoHelper.initTableInfo(assistant, AgentSkill.class);
        TableInfoHelper.initTableInfo(assistant, Skill.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
    }

    private final TaskDelegateService delegateService;

    private final TaskMandateService mandateService;

    private final TaskMapper taskMapper;

    private final JdbcTemplate jdbc;

    private final TransactionTemplate tx;

    private final List<Long> createdTaskIds = new ArrayList<>();

    @Autowired
    TaskDelegateRealDbTest(TaskDelegateService delegateService,
                           TaskMandateService mandateService,
                           TaskMapper taskMapper,
                           JdbcTemplate jdbc,
                           DataSourceTransactionManager transactionManager) {
        this.delegateService = delegateService;
        this.mandateService = mandateService;
        this.taskMapper = taskMapper;
        this.jdbc = jdbc;
        this.tx = new TransactionTemplate(transactionManager);
    }

    @BeforeEach
    void requireDb() {
        assumeTrue(dbReachable(), "MySQL 不可用，未实测");
        assumeTrue(owner() != null, "dev 库无可用 agent_configs");
    }

    @Test
    @DisplayName("V-1：创建 child task/run/mandate，agent_run_id=run_id，父/子关系与工具交集正确")
    void delegate_createsChildTaskRunMandate() {
        Owner owner = owner();
        long parentId = insertParent(owner, null, null);
        List<String> parentTools = List.of("file_read", "file_write");
        Task parent = taskMapper.selectById(parentId);
        mandateService.ensureIssued(parent, parentTools);

        Set<String> childSkills = childSkills(owner.agentId());
        List<String> expected = new ArrayList<>(new TreeSet<>(parentTools));
        expected.retainAll(childSkills);
        List<String> allowlist = new ArrayList<>();
        if (expected.contains("file_read")) {
            allowlist.add("file_read");
            expected = List.of("file_read");
        }

        InternalDelegateRequest request = new InternalDelegateRequest();
        request.setAgentId(owner.agentId());
        request.setDescription("调研 X 的三个方案");
        request.setRole("researcher");
        request.setToolAllowlist(allowlist);
        request.setBudget(1234);
        request.setConstraints(List.of("只读，不写文件"));
        request.setReferences(List.of("message:901", "path:docs/spec.md"));
        request.setContextPolicy("isolated");

        InternalDelegateData data = delegateService.delegate(parentId, request);

        assertTrue(data.isAccepted(), "应受理：" + data.getReasonCode() + " " + data.getReason());
        assertNotNull(data.getTaskId());
        assertNotNull(data.getAgentRunId());
        assertEquals("created", data.getStatus());
        createdTaskIds.add(data.getTaskId());

        // tasks：父子关系 + 隔离子任务输入（description + 约束 + 引用）
        Map<String, Object> child = jdbc.queryForMap(
                "SELECT parent_task_id, agent_id, user_id, status, input_text, workspace_path,"
                        + " token_budget, mandate_id FROM tasks WHERE id = ?", data.getTaskId());
        assertEquals(parentId, ((Number) child.get("parent_task_id")).longValue());
        assertEquals(owner.agentId(), ((Number) child.get("agent_id")).longValue());
        assertEquals(owner.userId(), ((Number) child.get("user_id")).longValue());
        assertEquals("created", child.get("status"));
        String input = String.valueOf(child.get("input_text"));
        assertTrue(input.startsWith("调研 X 的三个方案"));
        assertTrue(input.contains("只读，不写文件"));
        assertTrue(input.contains("message:901"));
        assertEquals(1234, ((Number) child.get("token_budget")).intValue());
        assertNotNull(child.get("mandate_id"));

        // task_runs：agent_run_id = run_id（D1）
        Map<String, Object> run = jdbc.queryForMap(
                "SELECT run_id, state, attempt_no FROM task_runs WHERE task_id = ?", data.getTaskId());
        assertEquals(data.getAgentRunId(), run.get("run_id"));
        assertEquals("pending", run.get("state"));
        assertEquals(1, ((Number) run.get("attempt_no")).intValue());

        // task_mandates：工具集 = 父 mandate ∩ 子 agent 技能 ∩ allowlist（只收紧）
        String scopeJson = jdbc.queryForObject(
                "SELECT scope_json FROM task_mandates WHERE task_id = ?", String.class, data.getTaskId());
        assertNotNull(scopeJson);
        assertTrue(scopeJson.contains("allowed_tools"));
        for (String tool : expected) {
            assertTrue(scopeJson.contains("\"" + tool + "\""), "应含有效工具 " + tool + "：" + scopeJson);
        }
        assertEquals(new ArrayList<>(expected), data.getEffectiveTools());
        if (!allowlist.isEmpty()) {
            assertFalse(scopeJson.contains("\"file_write\""), "allowlist 外的工具必须被收紧：" + scopeJson);
        }

        // dispatched 事件与父任务不变
        assertEquals(1, count("SELECT COUNT(*) FROM task_events WHERE task_id = ? AND event_type = 'dispatched'",
                data.getTaskId()));
        assertEquals("created", jdbc.queryForObject(
                "SELECT status FROM tasks WHERE id = ?", String.class, parentId));
        assertEquals(0, count("SELECT COUNT(*) FROM task_runs WHERE task_id = ?", parentId),
                "delegate 不得给父任务新建 run");

        // 子 Agent 配置不含密钥
        assertNotNull(data.getAgentConfig());
        assertNotNull(data.getAgentConfig().getSkills());
        for (var skill : data.getAgentConfig().getSkills()) {
            assertTrue(expected.contains(skill.getSkillCode()), "下发的技能应只含有效工具集");
        }

        // WB-10：子 Mandate 引用回传（Python 执行前复核用），与库内实际签发一致
        assertNotNull(data.getMandate());
        assertEquals(child.get("mandate_id") instanceof Number
                        ? ((Number) child.get("mandate_id")).longValue() : -1L,
                data.getMandate().getMandateId().longValue());
        assertNotNull(data.getMandate().getPolicyVersion());
        assertFalse(data.getMandate().getPolicyVersion().isBlank());
        assertEquals(data.getEffectiveTools(), data.getMandate().getAllowedTools());
        assertEquals(parent.getWorkspacePath(), data.getMandate().getWorkspacePath());
    }

    @Test
    @DisplayName("V-1：父工具与子 Agent 技能交集为空 → no_effective_tools，不落任何行")
    void delegate_emptyIntersection_rejected() {
        Owner owner = owner();
        long parentId = insertParent(owner, null, null);
        Task parent = taskMapper.selectById(parentId);
        // 父授权里只有一个子 Agent 不可能绑定的工具 → 交集为空
        mandateService.ensureIssued(parent, List.of("tool_not_bound_by_child_agent"));

        assertRejected(parentId, request(owner.agentId()),
                TaskDelegateService.REASON_NO_EFFECTIVE_TOOLS);

        assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
        assertEquals(0, count(
                "SELECT COUNT(*) FROM task_runs r JOIN tasks t ON t.id = r.task_id"
                        + " WHERE t.parent_task_id = ?", parentId), "空交集不得创建子 run");
        assertEquals(0, count(
                "SELECT COUNT(*) FROM task_mandates m JOIN tasks t ON t.id = m.task_id"
                        + " WHERE t.parent_task_id = ?", parentId), "空交集不得签发子 Mandate");
    }

    @Test
    @DisplayName("V-2：请求工具在子 Agent 技能内但不在父 mandate → permission_widening")
    void delegate_requestChildOnlyTool_rejectedAsWidening() {
        Owner owner = owner();
        Set<String> childSkills = childSkills(owner.agentId());
        String childOnly = childSkills.stream()
                .filter(code -> !"file_read".equals(code))
                .findFirst().orElse(null);
        assumeTrue(childOnly != null, "子 Agent 只有一个技能，无法构造「子有父无」用例");

        long parentId = insertParent(owner, null, null);
        Task parent = taskMapper.selectById(parentId);
        mandateService.ensureIssued(parent, List.of("file_read"));

        InternalDelegateRequest widen = request(owner.agentId());
        widen.setToolAllowlist(List.of(childOnly));
        assertRejected(parentId, widen, TaskDelegateService.REASON_PERMISSION_WIDENING);
        assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
    }

    @Test
    @DisplayName("V-3：permission_mode 非法拒绝；auto→workspace_write；未指定为 null")
    void delegate_permissionMode_matrix() {
        Owner owner = owner();

        // 非法枚举 → invalid_request，不落行
        long invalidParent = insertParent(owner, null, null);
        issueMandate(invalidParent, owner);
        InternalDelegateRequest invalid = request(owner.agentId());
        invalid.setPermissionMode("root_access");
        assertRejected(invalidParent, invalid, TaskDelegateService.REASON_INVALID_REQUEST);
        assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", invalidParent));

        // auto → workspace_write（子 run 不自动放行高风险）
        long autoParent = insertParent(owner, null, null);
        issueMandate(autoParent, owner);
        InternalDelegateRequest auto = request(owner.agentId());
        auto.setPermissionMode("auto");
        InternalDelegateData autoData = delegateService.delegate(autoParent, auto);
        assertTrue(autoData.isAccepted(), "auto 应被接受：" + autoData.getReasonCode());
        createdTaskIds.add(autoData.getTaskId());
        assertEquals("workspace_write", autoData.getPermissionMode());

        // 未指定 → null（执行侧按父全局模式，只收紧）
        long plainParent = insertParent(owner, null, null);
        issueMandate(plainParent, owner);
        InternalDelegateData plain = delegateService.delegate(plainParent, request(owner.agentId()));
        assertTrue(plain.isAccepted(), "未指定模式应被接受：" + plain.getReasonCode());
        createdTaskIds.add(plain.getTaskId());
        assertNull(plain.getPermissionMode());

        // read_only 原样回显（只收紧由执行侧 min 完成）
        long roParent = insertParent(owner, null, null);
        issueMandate(roParent, owner);
        InternalDelegateRequest readOnly = request(owner.agentId());
        readOnly.setPermissionMode("read_only");
        InternalDelegateData roData = delegateService.delegate(roParent, readOnly);
        assertTrue(roData.isAccepted(), "read_only 应被接受：" + roData.getReasonCode());
        createdTaskIds.add(roData.getTaskId());
        assertEquals("read_only", roData.getPermissionMode());
    }

    @Test
    @DisplayName("V-4（WB-11）：isolation/write_scope/base_ref 形态校验与 additive 回显（Java 不建 worktree）")
    void delegate_worktreeFields_additiveAndValidated() {
        Owner owner = owner();

        // 合法 worktree 请求：受理并原样回显；Java 不执行 git → 子任务 workspace_path 仍为父工作区
        long okParent = insertParent(owner, null, null);
        issueMandate(okParent, owner);
        InternalDelegateRequest worktree = request(owner.agentId());
        worktree.setIsolation("worktree");
        worktree.setWriteScope(new DelegateWriteScope("files", List.of("src/", "docs/x.md")));
        worktree.setBaseRef("HEAD");
        InternalDelegateData data = delegateService.delegate(okParent, worktree);
        assertTrue(data.isAccepted(), "worktree 请求应受理：" + data.getReasonCode());
        createdTaskIds.add(data.getTaskId());
        assertEquals("worktree", data.getIsolation());
        assertNotNull(data.getWriteScope());
        assertEquals("files", data.getWriteScope().getMode());
        assertEquals(List.of("src/", "docs/x.md"), data.getWriteScope().getPaths());
        assertEquals("HEAD", data.getBaseRef());
        assertEquals("/tmp", jdbc.queryForObject(
                "SELECT workspace_path FROM tasks WHERE id = ?", String.class, data.getTaskId()),
                "Java 不创建 worktree，workspace_path 仍由 Python 执行侧指向 worktree");

        // 缺省 isolation = shared，write_scope/base_ref 为 null（additive 零差异）
        long plainParent = insertParent(owner, null, null);
        issueMandate(plainParent, owner);
        InternalDelegateData plain = delegateService.delegate(plainParent, request(owner.agentId()));
        assertTrue(plain.isAccepted());
        createdTaskIds.add(plain.getTaskId());
        assertEquals("shared", plain.getIsolation());
        assertNull(plain.getWriteScope());
        assertNull(plain.getBaseRef());

        // 非法 isolation
        long invalidIsolationParent = insertParent(owner, null, null);
        issueMandate(invalidIsolationParent, owner);
        InternalDelegateRequest invalidIsolation = request(owner.agentId());
        invalidIsolation.setIsolation("vm");
        assertRejected(invalidIsolationParent, invalidIsolation, TaskDelegateService.REASON_INVALID_REQUEST);

        // 只读 + worktree
        long readOnlyParent = insertParent(owner, null, null);
        issueMandate(readOnlyParent, owner);
        InternalDelegateRequest readOnly = request(owner.agentId());
        readOnly.setIsolation("worktree");
        readOnly.setPermissionMode("read_only");
        assertRejected(readOnlyParent, readOnly, TaskDelegateService.REASON_INVALID_REQUEST);

        // base_ref 仅 worktree 可用
        long sharedBaseParent = insertParent(owner, null, null);
        issueMandate(sharedBaseParent, owner);
        InternalDelegateRequest sharedBase = request(owner.agentId());
        sharedBase.setBaseRef("HEAD");
        assertRejected(sharedBaseParent, sharedBase, TaskDelegateService.REASON_INVALID_REQUEST);

        // write_scope 形态：workspace 模式不允许 paths；files 模式必须非空
        long badScopeParent = insertParent(owner, null, null);
        issueMandate(badScopeParent, owner);
        InternalDelegateRequest badWorkspaceScope = request(owner.agentId());
        badWorkspaceScope.setWriteScope(
                new DelegateWriteScope("workspace", List.of("src/")));
        assertRejected(badScopeParent, badWorkspaceScope, TaskDelegateService.REASON_INVALID_REQUEST);

        InternalDelegateRequest emptyFilesScope = request(owner.agentId());
        emptyFilesScope.setWriteScope(new DelegateWriteScope("files", List.of()));
        assertRejected(badScopeParent, emptyFilesScope, TaskDelegateService.REASON_INVALID_REQUEST);

        // 所有拒绝都不新增子任务（badScopeParent 两次拒绝后仍为 0）
        for (long parentId : List.of(invalidIsolationParent, readOnlyParent,
                sharedBaseParent, badScopeParent)) {
            assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId),
                    "拒绝后不得新增子任务：" + parentId);
        }
    }

    @Test
    @DisplayName("V-4：拒绝矩阵（深度/子数/Agent/扩权/预算/超时/忙/策略/计划/依赖）均不落半套数据")
    void delegate_rejectionMatrix_noHalfWrites() {
        Owner owner = owner();

        // parent_not_found
        assertRejected(uniqueId(), request(owner.agentId()), TaskDelegateService.REASON_PARENT_NOT_FOUND);

        // parent 软删
        long deletedParent = insertParent(owner, null, null);
        jdbc.update("UPDATE tasks SET is_deleted = 1 WHERE id = ?", deletedParent);
        assertRejected(deletedParent, request(owner.agentId()), TaskDelegateService.REASON_PARENT_NOT_FOUND);

        // depth_limit：父本身是子任务
        long grandParent = insertParent(owner, null, null);
        long childParent = insertParent(owner, grandParent, null);
        assertRejected(childParent, request(owner.agentId()), TaskDelegateService.REASON_DEPTH_LIMIT);

        // children_limit：已有 4 个子任务
        long fullParent = insertParent(owner, null, null);
        issueMandate(fullParent, owner);
        for (int i = 0; i < TaskDelegateService.MAX_CHILDREN_PER_PARENT; i++) {
            insertChild(fullParent, owner, "done");
        }
        assertRejected(fullParent, request(owner.agentId()), TaskDelegateService.REASON_CHILDREN_LIMIT);
        assertEquals(4, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", fullParent));

        // agent_not_allowed：不存在的 Agent / 跨用户 Agent
        long noAuthParent = insertParent(owner, null, null);
        issueMandate(noAuthParent, owner);
        assertRejected(noAuthParent, request(999_999_999L), TaskDelegateService.REASON_AGENT_NOT_ALLOWED);
        Long foreignAgent = foreignAgent(owner.userId());
        if (foreignAgent != null) {
            assertRejected(noAuthParent, request(foreignAgent), TaskDelegateService.REASON_AGENT_NOT_ALLOWED);
        }

        // parent_not_authorized：无 Mandate
        long noMandateParent = insertParent(owner, null, null);
        assertRejected(noMandateParent, request(owner.agentId()),
                TaskDelegateService.REASON_PARENT_NOT_AUTHORIZED);

        // permission_widening：请求了交集外工具
        long widenParent = insertParent(owner, null, null);
        issueMandate(widenParent, owner);
        InternalDelegateRequest widening = request(owner.agentId());
        widening.setToolAllowlist(List.of("not_a_real_tool"));
        assertRejected(widenParent, widening, TaskDelegateService.REASON_PERMISSION_WIDENING);

        // budget_exhausted：父预算为 0（无剩余）
        long budgetParent = insertParent(owner, null, null);
        jdbc.update("UPDATE tasks SET token_budget = 0 WHERE id = ?", budgetParent);
        issueMandate(budgetParent, owner);
        assertRejected(budgetParent, requestWithBudget(owner.agentId(), 10),
                TaskDelegateService.REASON_BUDGET_EXHAUSTED);

        // timeout_exhausted：父已运行 2000s
        long timeoutParent = insertParent(owner, null, null);
        jdbc.update("UPDATE tasks SET started_at = ? WHERE id = ?",
                LocalDateTime.now().minusSeconds(2000), timeoutParent);
        issueMandate(timeoutParent, owner);
        assertRejected(timeoutParent, request(owner.agentId()),
                TaskDelegateService.REASON_TIMEOUT_EXHAUSTED);

        // agent_busy：同一 Agent 已有运行中的子任务
        long busyParent = insertParent(owner, null, null);
        issueMandate(busyParent, owner);
        insertChild(busyParent, owner, "executing");
        assertRejected(busyParent, request(owner.agentId()), TaskDelegateService.REASON_AGENT_BUSY);

        // context_policy / plan / budget / depends_on
        long miscParent = insertParent(owner, null, null);
        issueMandate(miscParent, owner);
        InternalDelegateRequest policy = request(owner.agentId());
        policy.setContextPolicy("parent_transcript");
        assertRejected(miscParent, policy, TaskDelegateService.REASON_CONTEXT_POLICY_UNSUPPORTED);

        InternalDelegateRequest plan = request(owner.agentId());
        plan.setCommandMode("plan");
        assertRejected(miscParent, plan, TaskDelegateService.REASON_PLAN_NOT_ALLOWED);

        assertRejected(miscParent, requestWithBudget(owner.agentId(), 0),
                TaskDelegateService.REASON_INVALID_REQUEST);

        InternalDelegateRequest badDep = request(owner.agentId());
        badDep.setDependsOn(List.of(grandParent));
        assertRejected(miscParent, badDep, TaskDelegateService.REASON_INVALID_REQUEST);

        // 所有拒绝都不应在任何父任务下新增子任务/run/mandate（fullParent/busyParent 是夹具例外）
        Map<Long, Integer> expectedChildren = new LinkedHashMap<>();
        expectedChildren.put(fullParent, TaskDelegateService.MAX_CHILDREN_PER_PARENT);
        expectedChildren.put(busyParent, 1);
        for (long parentId : List.of(noAuthParent, noMandateParent, widenParent,
                budgetParent, timeoutParent, miscParent, deletedParent, childParent)) {
            expectedChildren.put(parentId, 0);
        }
        for (Map.Entry<Long, Integer> entry : expectedChildren.entrySet()) {
            assertEquals(entry.getValue(),
                    count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", entry.getKey()),
                    "拒绝后不得新增子任务：" + entry.getKey());
        }
    }

    // ---------------------------------------------------------------------
    // 断言/夹具
    // ---------------------------------------------------------------------

    private void assertRejected(long parentId, InternalDelegateRequest request, String reasonCode) {
        InternalDelegateData data = delegateService.delegate(parentId, request);
        assertFalse(data.isAccepted(), "应拒绝（" + reasonCode + "），实际 accepted=true");
        assertEquals(reasonCode, data.getReasonCode());
        assertEquals("rejected", data.getStatus());
        // 未落任何子任务/run（父任务自身可能有夹具子任务，故只断言「没有新增」由调用方复核）
        if (count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId) == 0) {
            assertEquals(0, count(
                    "SELECT COUNT(*) FROM task_runs r JOIN tasks t ON t.id = r.task_id"
                            + " WHERE t.parent_task_id = ?", parentId));
        }
    }

    private InternalDelegateRequest request(long agentId) {
        InternalDelegateRequest request = new InternalDelegateRequest();
        request.setAgentId(agentId);
        request.setDescription("子任务说明");
        return request;
    }

    private InternalDelegateRequest requestWithBudget(long agentId, int budget) {
        InternalDelegateRequest request = request(agentId);
        request.setBudget(budget);
        return request;
    }

    private Owner owner() {
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT a.id AS agent_id, a.user_id FROM agent_configs a"
                        + " JOIN agent_skills s ON s.agent_id = a.id"
                        + " WHERE a.is_deleted = 0 GROUP BY a.id, a.user_id ORDER BY a.id LIMIT 1");
        if (rows.isEmpty()) {
            return null;
        }
        return new Owner(((Number) rows.get(0).get("user_id")).longValue(),
                ((Number) rows.get(0).get("agent_id")).longValue());
    }

    private Long foreignAgent(long userId) {
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT id FROM agent_configs WHERE user_id <> ? AND is_deleted = 0 ORDER BY id LIMIT 1",
                userId);
        return rows.isEmpty() ? null : ((Number) rows.get(0).get("id")).longValue();
    }

    private Set<String> childSkills(long agentId) {
        List<String> codes = jdbc.queryForList(
                "SELECT s.skill_code FROM agent_skills a JOIN skills s ON s.id = a.skill_id"
                        + " WHERE a.agent_id = ? AND s.is_active = 1", String.class, agentId);
        return new TreeSet<>(codes);
    }

    private long insertParent(Owner owner, Long parentTaskId, Integer tokenBudget) {
        long id = uniqueId();
        Task task = baseTask(owner, "wb8-delegate-parent", id);
        task.setParentTaskId(parentTaskId);
        task.setTokenBudget(tokenBudget);
        taskMapper.insert(task);
        createdTaskIds.add(id);
        return id;
    }

    private long insertChild(long parentId, Owner owner, String status) {
        long id = uniqueId();
        Task task = baseTask(owner, "wb8-delegate-child", id);
        task.setParentTaskId(parentId);
        task.setStatus(status);
        taskMapper.insert(task);
        createdTaskIds.add(id);
        return id;
    }

    private void issueMandate(long taskId, Owner owner) {
        Task task = taskMapper.selectById(taskId);
        tx.executeWithoutResult(status -> mandateService.ensureIssued(
                task, List.of("file_read", "file_write")));
    }

    private static Task baseTask(Owner owner, String title, long id) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(owner.userId());
        task.setAgentId(owner.agentId());
        task.setSessionId("wb8-delegate-" + id);
        task.setTitle(title);
        task.setInputText("x");
        task.setInputType("text");
        task.setCommandMode("goal");
        task.setWorkspacePath("/tmp");
        task.setStatus("created");
        task.setRetryCount(0);
        task.setPinned(0);
        task.setIsDeleted(0);
        task.setCreatedAt(LocalDateTime.now());
        task.setUpdatedAt(LocalDateTime.now());
        return task;
    }

    private int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private boolean dbReachable() {
        try {
            jdbc.queryForObject("SELECT 1", Integer.class);
            return true;
        } catch (RuntimeException ex) {
            return false;
        }
    }

    private static long uniqueId() {
        return 9_700_000_000L + Math.floorMod(
                System.nanoTime() + ID_SEQ.incrementAndGet() * 1_000_003L, 1_000_000_000L);
    }

    @org.junit.jupiter.api.AfterEach
    void cleanup() {
        for (long taskId : createdTaskIds) {
            jdbc.update("DELETE FROM llm_usage WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
        }
        createdTaskIds.clear();
    }

    // ---------------------------------------------------------------------
    // Spring 装配（真实 MySQL；@Transactional 由代理生效）
    // ---------------------------------------------------------------------

    @Configuration
    @EnableTransactionManagement(proxyTargetClass = true)
    static class DelegateDbConfig {

        @Bean
        DataSource dataSource() {
            String url = "jdbc:mysql://" + env("MYSQL_HOST", "localhost") + ":"
                    + env("MYSQL_PORT", "3307") + "/verbot"
                    + "?useUnicode=true&characterEncoding=UTF-8&useSSL=false"
                    + "&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai";
            DriverManagerDataSource ds = new DriverManagerDataSource(
                    url, env("MYSQL_USERNAME", "root"), env("MYSQL_PASSWORD", "verbot123"));
            ds.setDriverClassName("com.mysql.cj.jdbc.Driver");
            return ds;
        }

        @Bean
        JdbcTemplate jdbcTemplate(DataSource dataSource) {
            return new JdbcTemplate(dataSource);
        }

        @Bean
        DataSourceTransactionManager transactionManager(DataSource dataSource) {
            return new DataSourceTransactionManager(dataSource);
        }

        @Bean
        SqlSessionFactory sqlSessionFactory(DataSource dataSource) throws Exception {
            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(TaskMapper.class);
            configuration.addMapper(TaskRunMapper.class);
            configuration.addMapper(AgentSkillMapper.class);
            configuration.addMapper(SkillMapper.class);
            configuration.addMapper(AgentMapper.class);
            configuration.addMapper(ApiKeyMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            return factoryBean.getObject();
        }

        @Bean
        SqlSessionTemplate sqlSessionTemplate(SqlSessionFactory sqlSessionFactory) {
            return new SqlSessionTemplate(sqlSessionFactory);
        }

        @Bean
        TaskMapper taskMapper(SqlSessionTemplate template) {
            return template.getMapper(TaskMapper.class);
        }

        @Bean
        TaskRunMapper taskRunMapper(SqlSessionTemplate template) {
            return template.getMapper(TaskRunMapper.class);
        }

        @Bean
        AgentSkillMapper agentSkillMapper(SqlSessionTemplate template) {
            return template.getMapper(AgentSkillMapper.class);
        }

        @Bean
        SkillMapper skillMapper(SqlSessionTemplate template) {
            return template.getMapper(SkillMapper.class);
        }

        @Bean
        AgentMapper agentMapper(SqlSessionTemplate template) {
            return template.getMapper(AgentMapper.class);
        }

        @Bean
        ApiKeyMapper apiKeyMapper(SqlSessionTemplate template) {
            return template.getMapper(ApiKeyMapper.class);
        }

        @Bean
        TaskDispatchLimiter taskDispatchLimiter(JdbcTemplate jdbcTemplate) {
            return new TaskDispatchLimiter(jdbcTemplate, 12, 3);
        }

        @Bean
        TaskRunService taskRunService(TaskRunMapper taskRunMapper, JdbcTemplate jdbcTemplate,
                                      TaskDispatchLimiter taskDispatchLimiter) {
            return new TaskRunService(taskRunMapper, jdbcTemplate, taskDispatchLimiter,
                    new EventStore(jdbcTemplate));
        }

        @Bean
        TaskMandateService taskMandateService(JdbcTemplate jdbcTemplate,
                                              AgentSkillMapper agentSkillMapper,
                                              SkillMapper skillMapper) {
            return new TaskMandateService(jdbcTemplate, agentSkillMapper, skillMapper,
                    new ObjectMapper(), new EventStore(jdbcTemplate));
        }

        @Bean
        TaskWriteTxService taskWriteTxService(TaskMapper taskMapper, TaskRunService taskRunService,
                                              TaskMandateService taskMandateService,
                                              TaskDispatchLimiter taskDispatchLimiter,
                                              JdbcTemplate jdbcTemplate) {
            return new TaskWriteTxService(taskMapper, taskRunService, taskMandateService,
                    taskDispatchLimiter, jdbcTemplate);
        }

        @Bean
        AgentConfigAssembler agentConfigAssembler(AgentSkillMapper agentSkillMapper,
                                                  SkillMapper skillMapper) {
            return new AgentConfigAssembler(agentSkillMapper, skillMapper);
        }

        @Bean
        TaskDelegateService taskDelegateService(TaskMapper taskMapper, AgentMapper agentMapper,
                                                ApiKeyMapper apiKeyMapper,
                                                TaskMandateService taskMandateService,
                                                TaskWriteTxService taskWriteTxService,
                                                AgentConfigAssembler agentConfigAssembler,
                                                JdbcTemplate jdbcTemplate) {
            return new TaskDelegateService(taskMapper, agentMapper, apiKeyMapper,
                    taskMandateService, taskWriteTxService, agentConfigAssembler, jdbcTemplate);
        }

        private static String env(String key, String fallback) {
            String value = System.getenv(key);
            return (value == null || value.isBlank()) ? fallback : value;
        }
    }

    private record Owner(long userId, long agentId) {
    }
}
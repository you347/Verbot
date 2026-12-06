package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonDecomposeException;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.DecomposeAgentPayload;
import com.verbot.agent.client.dto.DecomposeSubtaskPayload;
import com.verbot.agent.client.dto.DecomposeTaskPayload;
import com.verbot.agent.client.dto.DecomposeTaskResult;
import com.verbot.agent.dto.response.AgentToolRef;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.task.dto.request.TaskDecomposeRequest;
import com.verbot.task.dto.response.TaskDecomposeData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;
import com.verbot.user.mapper.UserSettingMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.lang.reflect.Field;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * WB-7A Stage A · 自动拆解服务单测（纯 Mockito，不连 MySQL / Python）。
 *
 * <p>覆盖卡验收：仅 owner（404）、仅顶层（400）、参数校验（400）、
 * Agent 简目不含密钥、转发 Python、错误映射（422/502）、
 * <b>decompose 不写任何业务表/不派发</b>。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskDecomposeServiceTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private TaskStepMapper taskStepMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private PythonInternalClient pythonInternalClient;
    @Mock
    private AesUtils aesUtils;
    @Mock
    private AgentConfigAssembler agentConfigAssembler;
    @Mock
    private ObjectMapper objectMapper;
    @Mock
    private UserSettingMapper userSettingMapper;
    @Mock
    private JdbcTemplate jdbcTemplate;
    @Mock
    private TaskRunService taskRunService;
    @Mock
    private TaskMandateService taskMandateService;
    @Mock
    private TaskDispatchLimiter taskDispatchLimiter;
    @Mock
    private TaskStageService taskStageService;

    private TaskServiceImpl service;

    /** V2-A2：workspace 必须真实存在且为绝对目录（Windows 下 /tmp 不合法）。 */
    @TempDir
    static Path workspace;

    /** 纯单测无 Spring 容器：手工注册 lambda 查询所需的 TableInfo。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskStep.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
    }

    @BeforeEach
    void setUp() {
        TaskWriteTxService taskWriteTxService = new TaskWriteTxService(taskMapper, taskRunService,
                taskMandateService, taskDispatchLimiter, jdbcTemplate);
        service = new TaskServiceImpl(taskMapper, taskStepMapper, agentMapper, apiKeyMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, objectMapper,
                userSettingMapper, jdbcTemplate, taskRunService, taskMandateService,
                taskDispatchLimiter, taskStageService, taskWriteTxService,
                WorkspacePathGuard.defaults());
    }

    private static Task parentTask(Long parentTaskId) {
        Task task = new Task();
        task.setId(70L);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setStatus("created");
        task.setCommandMode("goal");
        task.setInputText("把接口文档补齐并做一次代码审查");
        task.setWorkspacePath(workspace.toString());
        task.setParentTaskId(parentTaskId);
        task.setCreatedAt(LocalDateTime.now());
        return task;
    }

    private static Agent agent(long id, String name, String role) {
        Agent agent = new Agent();
        agent.setId(id);
        agent.setUserId(1L);
        agent.setName(name);
        agent.setRoleDescription(role);
        agent.setIsDeleted(false);
        return agent;
    }

    private static DecomposeTaskResult result() {
        return new DecomposeTaskResult(List.of(
                new DecomposeSubtaskPayload(5L, "审查 API 命名并给出修改建议", List.of(), "只读审查"),
                new DecomposeSubtaskPayload(6L, "补齐接口文档", List.of(0), "写作"))
        );
    }

    private void stubTopLevelTaskAndAgents() {
        when(taskMapper.selectOne(any())).thenReturn(parentTask(null));
        when(agentMapper.selectList(any())).thenReturn(List.of(
                agent(5L, "reviewer", "只读代码审查"),
                agent(6L, "writer", "撰写文档")));
        when(agentConfigAssembler.loadToolRefs(5L)).thenReturn(
                List.of(new AgentToolRef(1L, "file_read", "读文件", "low")));
    }

    private void verifyNoBusinessWrites() {
        verify(taskMapper, never()).insert(any(Task.class));
        verify(taskMapper, never()).update(isNull(), any());
        verify(taskStepMapper, never()).insert(any(TaskStep.class));
        verify(taskRunService, never()).startRun(any(Task.class));
        verify(taskMandateService, never()).issue(any(Task.class));
        verify(pythonInternalClient, never()).runSupervisor(any());
    }

    @Test
    @DisplayName("成功：转发父任务输入 + Agent 简目，返回候选方案，且不写库/不派发")
    void decompose_forwardsSafeCatalogAndReturnsPlan() {
        stubTopLevelTaskAndAgents();
        when(pythonInternalClient.decomposeTask(any())).thenReturn(result());
        TaskDecomposeRequest request = new TaskDecomposeRequest();
        request.setMaxSubtasks(3);
        request.setInstruction("  优先只读操作  ");

        TaskDecomposeData data = service.decompose(1L, 70L, request);

        assertEquals(2, data.getSubtasks().size());
        assertEquals(5L, data.getSubtasks().get(0).getAgentId());
        assertEquals("审查 API 命名并给出修改建议", data.getSubtasks().get(0).getDescription());
        assertEquals(List.of(), data.getSubtasks().get(0).getDependsOn());
        assertEquals("只读审查", data.getSubtasks().get(0).getReason());
        assertEquals(List.of(0), data.getSubtasks().get(1).getDependsOn());

        ArgumentCaptor<DecomposeTaskPayload> captor =
                ArgumentCaptor.forClass(DecomposeTaskPayload.class);
        verify(pythonInternalClient).decomposeTask(captor.capture());
        DecomposeTaskPayload payload = captor.getValue();
        assertEquals(70L, payload.getParentTaskId());
        assertEquals(1L, payload.getUserId());
        assertEquals("把接口文档补齐并做一次代码审查", payload.getInputText());
        assertEquals(workspace.toString(), payload.getWorkspacePath());
        assertEquals(3, payload.getMaxSubtasks());
        assertEquals("优先只读操作", payload.getInstruction());
        assertEquals(2, payload.getAgents().size());

        DecomposeAgentPayload reviewer = payload.getAgents().get(0);
        assertEquals(5L, reviewer.getAgentId());
        assertEquals("reviewer", reviewer.getName());
        assertEquals("只读代码审查", reviewer.getDescription());
        assertEquals(List.of("file_read"), reviewer.getTools());

        verifyNoBusinessWrites();
    }

    @Test
    @DisplayName("Agent 简目类不含任何密钥字段（payload 结构门禁）")
    void decompose_payloadClassesHaveNoKeyFields() {
        for (Class<?> type : List.of(DecomposeTaskPayload.class, DecomposeAgentPayload.class)) {
            for (Field field : type.getDeclaredFields()) {
                String name = field.getName().toLowerCase();
                assertFalse(name.contains("key") || name.contains("secret") || name.contains("token"),
                        type.getSimpleName() + " 不应包含密钥字段：" + field.getName());
            }
        }
    }

    @Test
    @DisplayName("缺省参数：max_subtasks=3、instruction 为空串")
    void decompose_defaultsMaxSubtasksToThree() {
        stubTopLevelTaskAndAgents();
        when(pythonInternalClient.decomposeTask(any())).thenReturn(result());

        service.decompose(1L, 70L, null);

        ArgumentCaptor<DecomposeTaskPayload> captor =
                ArgumentCaptor.forClass(DecomposeTaskPayload.class);
        verify(pythonInternalClient).decomposeTask(captor.capture());
        assertEquals(3, captor.getValue().getMaxSubtasks());
        assertEquals("", captor.getValue().getInstruction());
    }

    @Test
    @DisplayName("仅 owner：任务不存在/不属于当前用户 → 40401，不调 Python")
    void decompose_rejectsUnknownOwnerTask() {
        when(taskMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.decompose(1L, 70L, new TaskDecomposeRequest()));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(pythonInternalClient, never()).decomposeTask(any());
    }

    @Test
    @DisplayName("仅顶层：子任务再拆解 → 40001，不查 Agent/不调 Python")
    void decompose_rejectsNonTopLevelTask() {
        when(taskMapper.selectOne(any())).thenReturn(parentTask(9L));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.decompose(1L, 70L, new TaskDecomposeRequest()));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertEquals("仅顶层任务支持自动拆解", ex.getMessage());
        verify(agentMapper, never()).selectList(any());
        verify(pythonInternalClient, never()).decomposeTask(any());
    }

    @Test
    @DisplayName("参数：max_subtasks 越界 → 40001，不调 Python")
    void decompose_rejectsOutOfRangeMaxSubtasks() {
        for (int value : List.of(1, 5, 0, -1)) {
            when(taskMapper.selectOne(any())).thenReturn(parentTask(null));
            TaskDecomposeRequest request = new TaskDecomposeRequest();
            request.setMaxSubtasks(value);

            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service.decompose(1L, 70L, request));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
            assertEquals("max_subtasks 必须在 2..4 之间", ex.getMessage());
        }
        verify(pythonInternalClient, never()).decomposeTask(any());
    }

    @Test
    @DisplayName("参数：instruction 超过 500 字 → 40001，不调 Python")
    void decompose_rejectsOverlongInstruction() {
        when(taskMapper.selectOne(any())).thenReturn(parentTask(null));
        TaskDecomposeRequest request = new TaskDecomposeRequest();
        request.setInstruction("补".repeat(501));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.decompose(1L, 70L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertEquals("instruction 不能超过 500 字", ex.getMessage());
        verify(pythonInternalClient, never()).decomposeTask(any());
    }

    @Test
    @DisplayName("无可用 Agent → 40001，不调 Python（不伪造方案）")
    void decompose_rejectsEmptyAgentCatalog() {
        when(taskMapper.selectOne(any())).thenReturn(parentTask(null));
        when(agentMapper.selectList(any())).thenReturn(List.of());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.decompose(1L, 70L, new TaskDecomposeRequest()));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(pythonInternalClient, never()).decomposeTask(any());
    }

    @Test
    @DisplayName("上游 422（模型输出不合法）原样透传，且不写库")
    void decompose_propagatesInvalidOutputException() {
        stubTopLevelTaskAndAgents();
        PythonDecomposeException upstream = new PythonDecomposeException(422,
                ResultCode.PARAM_INVALID.getCode(), "自动拆解失败：模型输出不合法，请重试或手工填写子任务");
        when(pythonInternalClient.decomposeTask(any())).thenThrow(upstream);

        PythonDecomposeException ex = assertThrows(PythonDecomposeException.class,
                () -> service.decompose(1L, 70L, new TaskDecomposeRequest()));

        assertSame(upstream, ex);
        assertEquals(422, ex.getHttpStatus());
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verifyNoBusinessWrites();
    }

    @Test
    @DisplayName("上游 502（超时/失败）原样透传，且不写库")
    void decompose_propagatesUpstreamFailure() {
        stubTopLevelTaskAndAgents();
        PythonDecomposeException upstream = new PythonDecomposeException(502,
                ResultCode.INTERNAL_ERROR.getCode(), "自动拆解服务不可用（模型调用失败或超时）");
        when(pythonInternalClient.decomposeTask(any())).thenThrow(upstream);

        PythonDecomposeException ex = assertThrows(PythonDecomposeException.class,
                () -> service.decompose(1L, 70L, new TaskDecomposeRequest()));

        assertSame(upstream, ex);
        assertEquals(502, ex.getHttpStatus());
        verifyNoBusinessWrites();
    }

    @Test
    @DisplayName("Python 返回空方案 → 502，不伪造子任务")
    void decompose_emptyResultMapsTo502() {
        stubTopLevelTaskAndAgents();
        when(pythonInternalClient.decomposeTask(any()))
                .thenReturn(new DecomposeTaskResult(List.of()));

        PythonDecomposeException ex = assertThrows(PythonDecomposeException.class,
                () -> service.decompose(1L, 70L, new TaskDecomposeRequest()));

        assertEquals(502, ex.getHttpStatus());
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        assertNotNull(ex.getMessage());
        verifyNoBusinessWrites();
    }
}
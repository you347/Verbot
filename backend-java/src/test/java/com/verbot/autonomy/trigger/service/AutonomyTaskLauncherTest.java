package com.verbot.autonomy.trigger.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.trigger.mapper.AutonomyTriggerMapper;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.TaskRunService;
import com.verbot.task.service.TaskService;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InOrder;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class AutonomyTaskLauncherTest {

    @Mock
    private AutonomyProperties properties;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private TaskMapper taskMapper;
    @Mock
    private TaskService taskService;
    @Mock
    private TaskRunService taskRunService;
    @Mock
    private AutonomyTriggerMapper triggerMapper;

    @InjectMocks
    private AutonomyTaskLauncher launcher;

    private AgentGoal goal;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Agent.class);
    }

    @BeforeEach
    void setUp() {
        AutonomyProperties.Execution execution = new AutonomyProperties.Execution();
        execution.setEnabled(true);
        when(properties.getExecution()).thenReturn(execution);

        goal = new AgentGoal();
        goal.setId(10L);
        goal.setUserId(7L);
        goal.setAgentId(3L);
        goal.setStatus("active");
        goal.setAutonomyLevel("L2");
        goal.setTitle("测试目标");
        goal.setObjective("完成测试");
        goal.setSuccessCriteria("可验证");

        Agent agent = new Agent();
        agent.setId(3L);
        agent.setUserId(7L);
        agent.setWorkspacePath("C:/workspace");
        agent.setIsDeleted(false);
        when(agentMapper.selectOne(any())).thenReturn(agent);
    }

    @Test
    @DisplayName("先建任务并绑定目标，再派发；无槽排队也保留 task_id")
    void createsBindsThenDispatches() {
        TaskCreateData created = new TaskCreateData(55L, "created", null);
        when(taskService.create(eq(7L), any(TaskCreateRequest.class))).thenReturn(created);
        when(triggerMapper.updateCurrentTask(10L, 7L, 55L)).thenReturn(1);
        when(taskService.execute(7L, 55L)).thenReturn(new TaskActionData(55L, "created", "queued"));

        AutonomyTaskLauncher.LaunchResult result = launcher.launch(goal);

        assertTrue(result.launched());
        assertEquals(55L, result.taskId());
        assertEquals("created", result.reasonCode());
        InOrder order = inOrder(taskService, triggerMapper, taskRunService);
        order.verify(taskService).create(eq(7L), any(TaskCreateRequest.class));
        order.verify(triggerMapper).updateCurrentTask(10L, 7L, 55L);
        order.verify(taskService).execute(7L, 55L);
        order.verify(taskRunService).annotateLatestRun(55L, 10L, "autonomy", "L2");
    }

    @Test
    @DisplayName("派发失败保留已建 task_id，并回填已有 run 追溯")
    void dispatchFailureKeepsTaskReference() {
        TaskCreateData created = new TaskCreateData(56L, "created", null);
        when(taskService.create(eq(7L), any(TaskCreateRequest.class))).thenReturn(created);
        when(triggerMapper.updateCurrentTask(10L, 7L, 56L)).thenReturn(1);
        when(taskService.execute(7L, 56L)).thenThrow(new IllegalStateException("dispatch boom"));

        AutonomyTaskLauncher.LaunchResult result = launcher.launch(goal);

        assertFalse(result.launched());
        assertEquals(56L, result.taskId());
        assertEquals("launch_failed", result.reasonCode());
        assertEquals("IllegalStateException: dispatch boom", result.error());
        org.mockito.Mockito.verify(taskRunService).annotateLatestRun(56L, 10L, "autonomy", "L2");
    }
}

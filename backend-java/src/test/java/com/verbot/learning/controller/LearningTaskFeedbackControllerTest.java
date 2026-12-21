package com.verbot.learning.controller;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.TaskFeedbackData;
import com.verbot.learning.dto.TaskFeedbackRequest;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import cn.dev33.satoken.stp.StpUtil;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class LearningTaskFeedbackControllerTest {

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private PythonInternalClient pythonInternalClient;

    private LearningTaskFeedbackController controller;
    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeEach
    void setUp() {
        controller = new LearningTaskFeedbackController(taskMapper, pythonInternalClient);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(7L);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private static Task task(long id, long userId, long agentId, String status) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setAgentId(agentId);
        task.setStatus(status);
        task.setIsDeleted(0);
        return task;
    }

    private static TaskFeedbackRequest request(boolean useful) {
        TaskFeedbackRequest request = new TaskFeedbackRequest();
        request.setUseful(useful);
        return request;
    }

    @Test
    @DisplayName("成功：owner 终态任务转发 Python 并返回 data")
    void feedback_success() {
        when(taskMapper.selectById(10L)).thenReturn(task(10L, 7L, 3L, "done"));
        TaskFeedbackData data = new TaskFeedbackData();
        data.setTaskId(10L);
        data.setSignal("explicit_positive");
        data.setApplied(2);
        when(pythonInternalClient.submitTaskFeedback(10L, 7L, 3L, true)).thenReturn(data);

        TaskFeedbackData out = controller.feedback(10L, request(true)).getData();

        assertSame(data, out);
        assertEquals(2, out.getApplied());
    }

    @Test
    @DisplayName("非终态/非 owner/缺少 useful 均拒绝且不调用 Python")
    void feedback_rejects_invalid() {
        when(taskMapper.selectById(11L)).thenReturn(task(11L, 7L, 3L, "executing"));
        BusinessException notDone = assertThrows(BusinessException.class,
                () -> controller.feedback(11L, request(true)));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), notDone.getCode());

        when(taskMapper.selectById(12L)).thenReturn(task(12L, 99L, 3L, "done"));
        BusinessException notOwner = assertThrows(BusinessException.class,
                () -> controller.feedback(12L, request(true)));
        assertEquals(ResultCode.NOT_FOUND.getCode(), notOwner.getCode());

        BusinessException missing = assertThrows(BusinessException.class,
                () -> controller.feedback(10L, null));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), missing.getCode());

        verify(pythonInternalClient, never()).submitTaskFeedback(anyLong(), anyLong(), anyLong(), anyBoolean());
    }
}

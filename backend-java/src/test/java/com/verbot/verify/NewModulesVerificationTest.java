package com.verbot.verify;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.entity.WorkflowSkill;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.agent.mapper.WorkflowSkillMapper;
import com.verbot.apikey.dto.request.ApiKeyCreateRequest;
import com.verbot.apikey.dto.response.ApiKeyItem;
import com.verbot.apikey.service.ApiKeyServiceImpl;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.conversation.service.ConversationServiceImpl;
import com.verbot.memory.entity.AgentMemory;
import com.verbot.memory.mapper.AgentMemoryMapper;
import com.verbot.memory.service.MemoryServiceImpl;
import com.verbot.notification.dto.response.NotificationReadAllData;
import com.verbot.notification.dto.response.UnreadCountData;
import com.verbot.notification.service.NotificationServiceImpl;
import com.verbot.output.dto.request.OutputUpdateRequest;
import com.verbot.output.dto.response.OutputDetail;
import com.verbot.output.service.OutputServiceImpl;
import com.verbot.output.service.OutputSnapshotStore;
import com.verbot.search.dto.response.SearchData;
import com.verbot.search.service.SearchServiceImpl;
import com.verbot.skill.dto.response.SkillDetail;
import com.verbot.skill.service.SkillServiceImpl;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import cn.dev33.satoken.stp.StpUtil;

import tools.jackson.databind.ObjectMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * P1 收口新增 7 个模块（apikey / skill / conversation / output / notification / memory / search）
 * 的关键不变量单元测试（纯 Mockito，不连 MySQL / Redis）。
 *
 * <p>覆盖：多用户隔离（越权 404/40402）、软删除、加密与掩码、删除保护、
 * JSON 字段（tags / parameters）转换、搜索范围过滤。</p>
 *
 * <p>登录态：新模块直接调用 {@code StpUtil.getLoginIdAsLong()}，故以 {@code mockStatic} 注入 userId=1。</p>
 */
@ExtendWith(MockitoExtension.class)
class NewModulesVerificationTest {

    /** 合法 AES-256 主密钥（64 位十六进制）。 */
    private static final String AES_KEY = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";

    private static final long USER_ID = 1L;

    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private com.verbot.model.mapper.ModelMapper modelMapper;
    @Mock
    private SkillMapper skillMapper;
    @Mock
    private WorkflowSkillMapper workflowSkillMapper;
    @Mock
    private NotificationMapper notificationMapper;
    @Mock
    private OutputMapper outputMapper;
    @Mock
    private OutputSnapshotStore outputSnapshotStore;
    @Mock
    private ConversationLogMapper conversationLogMapper;
    @Mock
    private GlobalMemoryMapper globalMemoryMapper;
    @Mock
    private AgentMemoryMapper agentMemoryMapper;
    @Mock
    private TaskMapper taskMapper;
    @Mock
    private PythonInternalClient pythonInternalClient;

    private final ObjectMapper objectMapper = new ObjectMapper();

    /** 纯单测无 Spring 容器，需手工注册 MyBatis-Plus 的 TableInfo 以解析 lambda 列名。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, Skill.class);
        TableInfoHelper.initTableInfo(assistant, WorkflowSkill.class);
        TableInfoHelper.initTableInfo(assistant, Notification.class);
        TableInfoHelper.initTableInfo(assistant, Output.class);
        TableInfoHelper.initTableInfo(assistant, ConversationLog.class);
        TableInfoHelper.initTableInfo(assistant, GlobalMemory.class);
        TableInfoHelper.initTableInfo(assistant, AgentMemory.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    // ---------------------------------------------------------------------
    // apikey
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("apikey.create：明文加密存储 + 只返回掩码，不落明文")
    void apiKeyCreate_encryptsAndMasks() {
        ApiKeyServiceImpl service = new ApiKeyServiceImpl(apiKeyMapper, agentMapper, modelMapper, new AesUtils(AES_KEY));

        ApiKeyCreateRequest request = new ApiKeyCreateRequest();
        request.setProvider("bailian");
        request.setAlias("我的百炼密钥");
        request.setApiKey("sk-abcdefghijklmnop");
        request.setModelName("qwen3.8-flash");

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            ApiKeyItem item = service.create(request);

            ArgumentCaptor<ApiKey> captor = ArgumentCaptor.forClass(ApiKey.class);
            verify(apiKeyMapper).insert(captor.capture());
            ApiKey saved = captor.getValue();

            assertEquals(USER_ID, saved.getUserId());
            assertFalse("sk-abcdefghijklmnop".equals(saved.getEncryptedKey()), "不得明文落库");
            assertEquals("sk-abcdefghijklmnop", new AesUtils(AES_KEY).decrypt(saved.getEncryptedKey()));
            assertEquals("sk-****mnop", saved.getKeyMask());
            assertEquals("sk-****mnop", item.getKeyMask());
        }
    }

    @Test
    @DisplayName("apikey.delete：被 Agent 绑定 → 拒绝删除（40301）")
    void apiKeyDelete_whenBound_rejected() {
        ApiKeyServiceImpl service = new ApiKeyServiceImpl(apiKeyMapper, agentMapper, modelMapper, new AesUtils(AES_KEY));

        ApiKey key = new ApiKey();
        key.setId(7L);
        key.setUserId(USER_ID);
        when(apiKeyMapper.selectOne(any())).thenReturn(key);
        when(agentMapper.selectCount(any())).thenReturn(2L);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            BusinessException ex = assertThrows(BusinessException.class, () -> service.delete(7L));
            assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
        }
    }

    @Test
    @DisplayName("apikey.delete：未被绑定 → 物理删除")
    void apiKeyDelete_whenFree_deletes() {
        ApiKeyServiceImpl service = new ApiKeyServiceImpl(apiKeyMapper, agentMapper, modelMapper, new AesUtils(AES_KEY));

        ApiKey key = new ApiKey();
        key.setId(7L);
        key.setUserId(USER_ID);
        when(apiKeyMapper.selectOne(any())).thenReturn(key);
        when(agentMapper.selectCount(any())).thenReturn(0L);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            service.delete(7L);
            verify(apiKeyMapper).deleteById(7L);
        }
    }

    // ---------------------------------------------------------------------
    // notification
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("notification.markAllRead：返回本次标记数量")
    void notificationMarkAllRead_countsUnread() {
        NotificationServiceImpl service = new NotificationServiceImpl(notificationMapper);
        when(notificationMapper.selectCount(any())).thenReturn(3L);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            NotificationReadAllData data = service.markAllRead();
            assertEquals(3, data.getMarkedCount());
            assertNotNull(data.getReadAt());
            verify(notificationMapper).update(any(), any());
        }
    }

    @Test
    @DisplayName("notification.unreadCount：返回未读数量")
    void notificationUnreadCount_returnsCount() {
        NotificationServiceImpl service = new NotificationServiceImpl(notificationMapper);
        when(notificationMapper.selectCount(any())).thenReturn(5L);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            UnreadCountData data = service.unreadCount();
            assertEquals(5, data.getCount());
        }
    }

    // ---------------------------------------------------------------------
    // memory
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("memory.listAgentPrivate：Agent 不属于当前用户 → 40402")
    void memoryListAgentPrivate_notOwned_throwsAgentNotFound() {
        MemoryServiceImpl service = new MemoryServiceImpl(
                globalMemoryMapper, agentMemoryMapper, agentMapper, pythonInternalClient);
        when(agentMapper.selectCount(any())).thenReturn(0L);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service.listAgentPrivate(999L, 1, 20));
            assertEquals(ResultCode.AGENT_NOT_FOUND.getCode(), ex.getCode());
        }
    }

    @Test
    @DisplayName("memory.deleteAgentPrivate：不属于该 Agent 的记忆 → 40401")
    void memoryDeleteAgentPrivate_notFound() {
        MemoryServiceImpl service = new MemoryServiceImpl(
                globalMemoryMapper, agentMemoryMapper, agentMapper, pythonInternalClient);
        when(agentMapper.selectCount(any())).thenReturn(1L);
        when(agentMemoryMapper.selectOne(any())).thenReturn(null);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service.deleteAgentPrivate(5L, 88L));
            assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        }
    }

    // ---------------------------------------------------------------------
    // output
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("output.update：tags 数组序列化为 JSON 落库，详情回读为数组")
    void outputUpdate_serializesTags() {
        OutputServiceImpl service = new OutputServiceImpl(outputMapper, objectMapper, outputSnapshotStore);

        Output existing = new Output();
        existing.setId(3L);
        existing.setUserId(USER_ID);
        existing.setFileName("report.md");
        existing.setFileType("md");
        existing.setFilePath("output/report.md");
        existing.setIsDeleted(false);
        existing.setTags("[\"旧标签\"]");
        when(outputMapper.selectOne(any())).thenReturn(existing);

        OutputUpdateRequest request = new OutputUpdateRequest();
        request.setTags(List.of("报告", "财务"));

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            OutputDetail detail = service.update(3L, request);

            ArgumentCaptor<Output> captor = ArgumentCaptor.forClass(Output.class);
            verify(outputMapper).updateById(captor.capture());
            assertEquals("[\"报告\",\"财务\"]", captor.getValue().getTags());
            assertEquals(List.of("旧标签"), detail.getTags());
        }
    }

    @Test
    @DisplayName("output.delete：软删除置 is_deleted=1，不物理删除")
    void outputDelete_softDeletes() {
        OutputServiceImpl service = new OutputServiceImpl(outputMapper, objectMapper, outputSnapshotStore);

        Output existing = new Output();
        existing.setId(3L);
        existing.setUserId(USER_ID);
        existing.setIsDeleted(false);
        when(outputMapper.selectOne(any())).thenReturn(existing);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            assertEquals(Boolean.TRUE, service.delete(3L).getIsDeleted());
            verify(outputMapper).update(any(), any());
        }
    }

    // ---------------------------------------------------------------------
    // skill
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("skill.getDetail：parameters JSON 字符串解析为对象；不存在 → 40401")
    void skillGetDetail_parsesParameters() {
        SkillServiceImpl service = new SkillServiceImpl(workflowSkillMapper, objectMapper);

        WorkflowSkill skill = new WorkflowSkill();
        skill.setId(1L);
        skill.setSkillCode("frontend_design");
        skill.setName("前端设计");
        skill.setWorkflow("先确认方向，再写代码");
        skill.setConstraints("必须可运行");
        skill.setRequiredTools("[\"file_read\",\"file_write\"]");
        skill.setPhase("P1");
        skill.setIsActive(true);
        when(workflowSkillMapper.selectById(1L)).thenReturn(skill);
        when(workflowSkillMapper.selectById(99L)).thenReturn(null);

        SkillDetail detail = service.getDetail(1L);
        assertEquals("先确认方向，再写代码", detail.getWorkflow());
        assertEquals(List.of("file_read", "file_write"), detail.getRequiredTools());

        BusinessException ex = assertThrows(BusinessException.class, () -> service.getDetail(99L));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    // ---------------------------------------------------------------------
    // conversation
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("conversation.listByAgent：Agent 不属于当前用户 → 40402")
    void conversationList_notOwned_throwsAgentNotFound() {
        ConversationServiceImpl service =
                new ConversationServiceImpl(conversationLogMapper, agentMapper, objectMapper);
        when(agentMapper.selectCount(any())).thenReturn(0L);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service.listByAgent(999L, 1, 50));
            assertEquals(ResultCode.AGENT_NOT_FOUND.getCode(), ex.getCode());
        }
    }

    // ---------------------------------------------------------------------
    // search
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("search：type=tasks 时仅查任务，其余类目为空数组；空关键词 → 40001")
    void search_scopeFiltering() {
        SearchServiceImpl service =
                new SearchServiceImpl(outputMapper, taskMapper, conversationLogMapper, skillMapper);

        Task task = new Task();
        task.setId(11L);
        task.setTitle("整理会议纪要");
        task.setStatus("done");
        task.setCreatedAt(LocalDateTime.now());
        when(taskMapper.selectList(any())).thenReturn(List.of(task));

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);

            SearchData data = service.search("纪要", "tasks", 1, 20);
            assertEquals(1, data.getTasks().size());
            assertEquals("整理会议纪要", data.getTasks().get(0).getTitle());
            assertTrue(data.getOutputs().isEmpty());
            assertTrue(data.getConversations().isEmpty());
            assertTrue(data.getSkills().isEmpty());

            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service.search("  ", "all", 1, 20));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        }
    }

    @Test
    @DisplayName("search：未登录 → 40101")
    void search_notLoggedIn_throwsUnauthorized() {
        SearchServiceImpl service =
                new SearchServiceImpl(outputMapper, taskMapper, conversationLogMapper, skillMapper);
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenThrow(new cn.dev33.satoken.exception.NotLoginException(
                    cn.dev33.satoken.exception.NotLoginException.NOT_TOKEN, "login", "未提供 token"));
            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service.search("x", "all", 1, 20));
            assertEquals(ResultCode.UNAUTHORIZED.getCode(), ex.getCode());
        }
    }

    @Test
    @DisplayName("output.parseTags：非法 JSON 降级为 null（不伪造）")
    void outputDetail_invalidTags_degradesToNull() {
        OutputServiceImpl service = new OutputServiceImpl(outputMapper, objectMapper, outputSnapshotStore);

        Output existing = new Output();
        existing.setId(4L);
        existing.setUserId(USER_ID);
        existing.setIsDeleted(false);
        existing.setTags("{not-an-array");
        when(outputMapper.selectOne(any())).thenReturn(existing);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            assertNull(service.getDetail(4L).getTags());
        }
    }
}

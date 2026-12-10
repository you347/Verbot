package com.verbot.agent.service;

import com.baomidou.mybatisplus.annotation.DbType;
import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.AbstractWrapper;
import com.baomidou.mybatisplus.core.conditions.SharedString;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.extension.plugins.MybatisPlusInterceptor;
import com.baomidou.mybatisplus.extension.plugins.inner.PaginationInnerInterceptor;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.dto.response.AgentListItem;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.PageResult;
import com.verbot.common.util.AesUtils;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.workspace.service.WorkspaceService;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.data.redis.core.RedisTemplate;

import tools.jackson.databind.ObjectMapper;

import java.lang.reflect.Field;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 分页查询与分页依赖验证（T4 收尾·任务2）。
 *
 * <p>覆盖两点：</p>
 * <ol>
 *   <li><b>分页依赖可用</b>：pom 新增的 {@code com.baomidou:mybatis-plus-jsqlparser:3.5.17}
 *       使 {@code PaginationInnerInterceptor} 与其传递依赖 JSqlParser 进入 classpath，
 *       本次断言两者均可加载并注册进 {@link MybatisPlusInterceptor}。</li>
 *   <li><b>分页查询边界正确</b>：当前 {@link AgentServiceImpl} 采用
 *       {@code selectCount} + 手工 {@code LIMIT/OFFSET}（因仓库不存在
 *       {@code MybatisPlusConfig}，未注册分页拦截器）。本测试断言
 *       {@code page=3,size=10} 生成的追加 SQL 恰为 {@code LIMIT 10 OFFSET 20}，
 *       且 {@link PageResult} 的 {@code page/size/total} 与请求一致。</li>
 * </ol>
 */
@ExtendWith(MockitoExtension.class)
class PaginationVerificationTest {

    @Mock
    private AgentMapper agentMapper;
    @Mock
    private AgentSkillMapper agentSkillMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private com.verbot.model.mapper.ModelMapper modelMapper;
    @Mock
    private TaskMapper taskMapper;
    @Mock
    private PythonInternalClient pythonInternalClient;
    @Mock
    private AesUtils aesUtils;
    @Mock
    private AgentConfigAssembler agentConfigAssembler;
    @Mock
    private RedisTemplate<String, String> redisTemplate;
    @Mock
    private ObjectMapper objectMapper;
    @Mock
    private WorkspaceService workspaceService;

    private AgentServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, AgentSkill.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    @BeforeEach
    void setUp() {
        service = new AgentServiceImpl(agentMapper, agentSkillMapper, apiKeyMapper, modelMapper, taskMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, redisTemplate, objectMapper,
                workspaceService);
    }

    @Test
    @DisplayName("分页依赖：PaginationInnerInterceptor 与 JSqlParser 已在 classpath 且可注册")
    void paginationInterceptorIsAvailable() {
        MybatisPlusInterceptor interceptor = new MybatisPlusInterceptor();
        PaginationInnerInterceptor pagination = new PaginationInnerInterceptor(DbType.MYSQL);
        interceptor.addInnerInterceptor(pagination);

        assertEquals(1, interceptor.getInterceptors().size());
        assertSame(pagination, interceptor.getInterceptors().get(0));
        assertDoesNotThrow(() -> Class.forName("net.sf.jsqlparser.parser.CCJSqlParser"));
    }

    @Test
    @SuppressWarnings({"unchecked", "rawtypes"})
    @DisplayName("分页查询：page=3,size=10 -> LIMIT 10 OFFSET 20 且 PageResult 边界一致")
    void list_appliesManualLimitOffset() throws Exception {
        when(agentMapper.selectCount(any())).thenReturn(25L);
        when(agentMapper.selectList(any())).thenReturn(List.of());

        PageResult<AgentListItem> result = service.list(1L, 3, 10, null, false);

        assertEquals(3, result.getPage());
        assertEquals(10, result.getSize());
        assertEquals(25L, result.getTotal());
        assertTrue(result.getRecords().isEmpty());

        ArgumentCaptor<Wrapper<Agent>> captor = (ArgumentCaptor) ArgumentCaptor.forClass(Wrapper.class);
        verify(agentMapper).selectList(captor.capture());

        Field lastSqlField = AbstractWrapper.class.getDeclaredField("lastSql");
        lastSqlField.setAccessible(true);
        SharedString lastSql = (SharedString) lastSqlField.get(captor.getValue());
        assertEquals("LIMIT 10 OFFSET 20", lastSql.getStringValue().trim());
    }
}
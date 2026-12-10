package com.verbot.model.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.model.dto.request.ModelCreateRequest;
import com.verbot.model.dto.request.ModelUpdateRequest;
import com.verbot.model.dto.response.ModelItem;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;

import cn.dev33.satoken.stp.StpUtil;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.junit.jupiter.MockitoExtension;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link ModelServiceImpl} 单元测试（纯 Mockito）。
 *
 * <p>覆盖：归属隔离、同 Key 同模型唯一、provider 复制、默认值、部分更新、
 * 被 Agent 引用不可删、停用允许。</p>
 */
@ExtendWith(MockitoExtension.class)
class ModelServiceImplTest {

    private static final long USER_ID = 1L;

    @Mock
    private ModelMapper modelMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private AgentMapper agentMapper;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Model.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);
    }

    private ModelServiceImpl service() {
        return new ModelServiceImpl(modelMapper, apiKeyMapper, agentMapper);
    }

    private ApiKey key(long id) {
        ApiKey key = new ApiKey();
        key.setId(id);
        key.setUserId(USER_ID);
        key.setProvider("bailian");
        key.setAlias("我的百炼");
        key.setBaseUrl("https://dashscope.aliyuncs.com/compatible-mode/v1");
        key.setIsActive(true);
        return key;
    }

    @Test
    @DisplayName("create：复制 Key 的 provider、默认值落库")
    void create_copiesProviderAndDefaults() {
        when(apiKeyMapper.selectOne(any())).thenReturn(key(7L));
        when(modelMapper.selectCount(any())).thenReturn(0L);

        ModelCreateRequest request = new ModelCreateRequest();
        request.setApiKeyId(7L);
        request.setModelName(" qwen3.8-flash ");
        request.setDisplayName(" 通义千问 Flash ");

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            ModelItem item = service().create(request);

            ArgumentCaptor<Model> captor = ArgumentCaptor.forClass(Model.class);
            verify(modelMapper).insert(captor.capture());
            Model saved = captor.getValue();
            assertEquals(USER_ID, saved.getUserId());
            assertEquals(7L, saved.getApiKeyId());
            assertEquals("bailian", saved.getProvider());
            assertEquals("qwen3.8-flash", saved.getModelName());
            assertEquals("通义千问 Flash", saved.getDisplayName());
            assertFalse(saved.getSupportsVision());
            assertFalse(saved.getEnableThinking());
            assertEquals(true, saved.getIsActive());
            assertEquals(0, saved.getSortOrder());
            assertNull(saved.getBaseUrl());
            assertEquals("qwen3.8-flash", item.getModelName());
        }
    }

    @Test
    @DisplayName("create：Key 不属于当前用户 → 40001，且不落库")
    void create_keyNotOwned_rejected() {
        when(apiKeyMapper.selectOne(any())).thenReturn(null);

        ModelCreateRequest request = new ModelCreateRequest();
        request.setApiKeyId(7L);
        request.setModelName("m");
        request.setDisplayName("M");

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            BusinessException ex = assertThrows(BusinessException.class, () -> service().create(request));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
            verify(modelMapper, never()).insert(any(Model.class));
        }
    }

    @Test
    @DisplayName("create：同 Key 同模型 → 40001（预检，不依赖唯一键异常）")
    void create_duplicated_rejected() {
        when(apiKeyMapper.selectOne(any())).thenReturn(key(7L));
        when(modelMapper.selectCount(any())).thenReturn(1L);

        ModelCreateRequest request = new ModelCreateRequest();
        request.setApiKeyId(7L);
        request.setModelName("qwen3.8-flash");
        request.setDisplayName("重复");

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            BusinessException ex = assertThrows(BusinessException.class, () -> service().create(request));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
            verify(modelMapper, never()).insert(any(Model.class));
        }
    }

    @Test
    @DisplayName("update：只更新非 null 字段，模型名/归属 Key 不可改")
    void update_partialFields() {
        Model existing = new Model();
        existing.setId(3L);
        existing.setUserId(USER_ID);
        existing.setModelName("qwen3.8-flash");
        existing.setDisplayName("旧名");
        existing.setApiKeyId(7L);
        when(modelMapper.selectOne(any())).thenReturn(existing);

        ModelUpdateRequest request = new ModelUpdateRequest();
        request.setDisplayName(" 新名 ");
        request.setSupportsVision(true);
        request.setIsActive(false);
        request.setSortOrder(5);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            service().update(3L, request);

            ArgumentCaptor<Model> captor = ArgumentCaptor.forClass(Model.class);
            verify(modelMapper).updateById(captor.capture());
            Model update = captor.getValue();
            assertEquals(3L, update.getId());
            assertEquals("新名", update.getDisplayName());
            assertEquals(true, update.getSupportsVision());
            assertEquals(false, update.getIsActive());
            assertEquals(5, update.getSortOrder());
            assertNull(update.getModelName(), "不支持更新模型名");
            assertNull(update.getApiKeyId(), "不支持更新归属 Key");
        }
    }

    @Test
    @DisplayName("update：越权（他人模型）→ 404")
    void update_notOwned_rejected() {
        when(modelMapper.selectOne(any())).thenReturn(null);

        ModelUpdateRequest request = new ModelUpdateRequest();
        request.setDisplayName("x");

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service().update(9L, request));
            assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
            verify(modelMapper, never()).updateById(any(Model.class));
        }
    }

    @Test
    @DisplayName("delete：被未删除 Agent 引用 → 40301，不物理删除")
    void delete_referenced_rejected() {
        when(modelMapper.selectOne(any())).thenReturn(model(3L));
        when(agentMapper.selectCount(any())).thenReturn(1L);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            BusinessException ex = assertThrows(BusinessException.class, () -> service().delete(3L));
            assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
            verify(modelMapper, never()).deleteById(3L);
        }
    }

    @Test
    @DisplayName("delete：未被引用 → 物理删除")
    void delete_free_deletes() {
        when(modelMapper.selectOne(any())).thenReturn(model(3L));
        when(agentMapper.selectCount(any())).thenReturn(0L);

        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            service().delete(3L);
            verify(modelMapper).deleteById(3L);
        }
    }

    private Model model(long id) {
        Model model = new Model();
        model.setId(id);
        model.setUserId(USER_ID);
        model.setApiKeyId(7L);
        model.setModelName("qwen3.8-flash");
        model.setDisplayName("通义千问 Flash");
        model.setIsActive(true);
        return model;
    }
}

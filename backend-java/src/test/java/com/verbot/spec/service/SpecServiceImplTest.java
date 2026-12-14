package com.verbot.spec.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.spec.dto.SpecCreateRequest;
import com.verbot.spec.dto.SpecDocumentItem;
import com.verbot.spec.dto.SpecUpdateRequest;
import com.verbot.spec.entity.SpecDocument;
import com.verbot.spec.mapper.SpecDocumentMapper;

import cn.dev33.satoken.stp.StpUtil;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link SpecServiceImpl} 单元测试（纯 Mockito，不连 MySQL）。
 *
 * <p>覆盖五条硬约束：创建时标题去空白并归属当前用户；列表严格按 user_id 过滤且
 * 按 updated_at 倒序；更新只动非 null 字段（空串=清空）；越权访问一律 404；
 * 空标题与超长段落返回参数非法。</p>
 */
@ExtendWith(MockitoExtension.class)
class SpecServiceImplTest {

    private static final long OWNER = 1L;

    private static final long SPEC_ID = 9L;

    @Mock
    private SpecDocumentMapper specMapper;

    private SpecServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    /** 纯单测无 Spring 容器，需手工注册 MyBatis-Plus 的 TableInfo 以解析 lambda 列名。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, SpecDocument.class);
    }

    @BeforeEach
    void setUp() {
        service = new SpecServiceImpl(specMapper);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
            stpUtilMock = null;
        }
    }

    private void login() {
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(OWNER);
    }

    private SpecDocument existingDoc() {
        SpecDocument doc = new SpecDocument();
        doc.setId(SPEC_ID);
        doc.setUserId(OWNER);
        doc.setTitle("旧标题");
        doc.setRequirement("旧需求");
        doc.setDesign("旧设计");
        doc.setTasks("旧任务");
        doc.setCreatedAt(LocalDateTime.of(2026, 12, 1, 10, 0, 0));
        doc.setUpdatedAt(LocalDateTime.of(2026, 12, 1, 10, 0, 0));
        return doc;
    }

    // ------------------------------------------------------------------
    // 创建
    // ------------------------------------------------------------------

    @Test
    @DisplayName("创建：标题去空白、归属当前用户、写入创建/更新时间")
    void create_trimsTitleAndSetsOwnerAndTimestamps() {
        login();
        LocalDateTime before = LocalDateTime.now();
        when(specMapper.insert(any(SpecDocument.class))).thenReturn(1);

        SpecDocumentItem item = service.create(
                new SpecCreateRequest("  我的规格文档  ", "需求正文", null, "任务正文"));

        ArgumentCaptor<SpecDocument> captor = ArgumentCaptor.forClass(SpecDocument.class);
        verify(specMapper).insert(captor.capture());
        SpecDocument saved = captor.getValue();
        assertEquals("我的规格文档", saved.getTitle());
        assertEquals(OWNER, saved.getUserId());
        assertEquals("需求正文", saved.getRequirement());
        assertNull(saved.getDesign(), "未传的段落保持 null，不写成空串");
        assertEquals("任务正文", saved.getTasks());
        assertEquals(saved.getCreatedAt(), saved.getUpdatedAt());
        assertFalse(saved.getCreatedAt().isBefore(before));
        assertEquals("我的规格文档", item.title());
    }

    @Test
    @DisplayName("创建：标题只有空白 -> 参数非法，不落库")
    void create_blankTitle_throwsParamInvalid() {
        login();

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.create(new SpecCreateRequest("   ", null, null, null)));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(specMapper, never()).insert(any(SpecDocument.class));
    }

    @Test
    @DisplayName("创建：单段正文超过 200000 字符 -> 参数非法，不落库")
    void create_tooLongParagraph_throwsParamInvalid() {
        login();
        String tooLong = "x".repeat(SpecServiceImpl.MAX_PARAGRAPH_CHARS + 1);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.create(new SpecCreateRequest("标题", tooLong, null, null)));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(specMapper, never()).insert(any(SpecDocument.class));
    }

    // ------------------------------------------------------------------
    // 列表 / 详情
    // ------------------------------------------------------------------

    @Test
    @DisplayName("列表：只查当前用户、按 updated_at 倒序，映射为 item")
    void list_filtersByOwnerAndOrdersByUpdatedAt() {
        login();
        SpecDocument newer = existingDoc();
        newer.setId(10L);
        newer.setUpdatedAt(LocalDateTime.of(2026, 12, 2, 9, 0, 0));
        when(specMapper.selectList(any())).thenReturn(List.of(newer, existingDoc()));

        List<SpecDocumentItem> items = service.list();

        assertEquals(2, items.size());
        assertEquals(10L, items.get(0).id());
        assertEquals("旧需求", items.get(0).requirement());

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<SpecDocument>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(specMapper).selectList(captor.capture());
        LambdaQueryWrapper<SpecDocument> wrapper = (LambdaQueryWrapper<SpecDocument>) captor.getValue();
        String sql = wrapper.getSqlSegment();
        assertTrue(sql.contains("user_id"), "必须带 user_id 条件: " + sql);
        assertTrue(wrapper.getParamNameValuePairs().containsValue(OWNER));
        assertTrue(sql.contains("updated_at DESC"), "必须按 updated_at 倒序: " + sql);
    }

    @Test
    @DisplayName("详情：本人文档返回 item")
    void get_owned_returnsItem() {
        login();
        SpecDocument doc = existingDoc();
        when(specMapper.selectOne(any())).thenReturn(doc);

        SpecDocumentItem item = service.get(SPEC_ID);

        assertEquals(SPEC_ID, item.id());
        assertEquals("旧标题", item.title());
        assertEquals("旧设计", item.design());
    }

    // ------------------------------------------------------------------
    // 更新
    // ------------------------------------------------------------------

    @Test
    @DisplayName("更新：只改非 null 字段，空串清空，updated_at 推进")
    void update_onlyTouchesNonNullFields() {
        login();
        SpecDocument doc = existingDoc();
        LocalDateTime originalCreatedAt = doc.getCreatedAt();
        when(specMapper.selectOne(any())).thenReturn(doc);

        SpecDocumentItem item = service.update(SPEC_ID,
                new SpecUpdateRequest("  新标题  ", null, "", null));

        assertEquals("新标题", doc.getTitle());
        assertEquals("旧需求", doc.getRequirement(), "未传的段落不能被清空");
        assertEquals("", doc.getDesign(), "传空串表示主动清空该段");
        assertEquals("旧任务", doc.getTasks());
        assertEquals(originalCreatedAt, doc.getCreatedAt(), "创建时间不变");
        assertTrue(doc.getUpdatedAt().isAfter(originalCreatedAt));
        assertEquals("新标题", item.title());
        verify(specMapper).updateById(doc);
    }

    @Test
    @DisplayName("更新：标题只有空白 -> 参数非法，不落库")
    void update_blankTitle_throwsParamInvalid() {
        login();
        SpecDocument doc = existingDoc();
        when(specMapper.selectOne(any())).thenReturn(doc);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(SPEC_ID, new SpecUpdateRequest("  ", null, null, null)));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(specMapper, never()).updateById(any(SpecDocument.class));
    }

    @Test
    @DisplayName("更新：单段正文超过 200000 字符 -> 参数非法，不落库")
    void update_tooLongParagraph_throwsParamInvalid() {
        login();
        SpecDocument doc = existingDoc();
        when(specMapper.selectOne(any())).thenReturn(doc);
        String tooLong = "y".repeat(SpecServiceImpl.MAX_PARAGRAPH_CHARS + 1);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(SPEC_ID, new SpecUpdateRequest(null, null, null, tooLong)));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertEquals("旧任务", doc.getTasks(), "校验失败不得改动内存实体");
        verify(specMapper, never()).updateById(any(SpecDocument.class));
    }

    // ------------------------------------------------------------------
    // 越权：一律按「不存在」处理
    // ------------------------------------------------------------------

    @Test
    @DisplayName("越权查询：别人的文档返回 NOT_FOUND")
    void get_notOwned_throwsNotFound() {
        login();
        when(specMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.get(SPEC_ID));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        assertEquals("规格文档不存在", ex.getMessage());
    }

    @Test
    @DisplayName("越权更新：别人的文档返回 NOT_FOUND，不落库")
    void update_notOwned_throwsNotFound() {
        login();
        when(specMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(SPEC_ID, new SpecUpdateRequest("新标题", null, null, null)));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(specMapper, never()).updateById(any(SpecDocument.class));
    }

    @Test
    @DisplayName("越权删除：别人的文档返回 NOT_FOUND，不删行")
    void delete_notOwned_throwsNotFound() {
        login();
        when(specMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.delete(SPEC_ID));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(specMapper, never()).deleteById(any(Long.class));
    }

    @Test
    @DisplayName("删除：本人文档按 id 删除")
    void delete_owned_deletesRow() {
        login();
        SpecDocument doc = existingDoc();
        when(specMapper.selectOne(any())).thenReturn(doc);
        when(specMapper.deleteById(SPEC_ID)).thenReturn(1);

        service.delete(SPEC_ID);

        verify(specMapper).deleteById(SPEC_ID);
    }
}

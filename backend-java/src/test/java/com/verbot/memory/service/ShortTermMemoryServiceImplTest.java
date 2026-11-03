package com.verbot.memory.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.common.exception.BusinessException;
import com.verbot.memory.dto.request.GlobalShortTermCreateRequest;
import com.verbot.memory.dto.response.AgentShortTermListData;
import com.verbot.memory.dto.response.GlobalShortTermClearData;
import com.verbot.memory.dto.response.GlobalShortTermCreateData;
import com.verbot.memory.dto.response.GlobalShortTermDeleteData;
import com.verbot.memory.dto.response.GlobalShortTermListData;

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
import org.springframework.data.redis.core.Cursor;
import org.springframework.data.redis.core.HashOperations;
import org.springframework.data.redis.core.ListOperations;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.data.redis.core.ScanOptions;

import tools.jackson.databind.ObjectMapper;

import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link ShortTermMemoryServiceImpl} 单元测试（纯 Mockito，不连 Redis / MySQL / Python）。
 *
 * <p>覆盖：20 条淘汰、TTL 刷新、entry_id 格式、值 JSON 格式、SCAN 合并与排序、
 * 空键语义、非法 JSON 降级、分层 limit 钳制、越权 404。</p>
 */
@ExtendWith(MockitoExtension.class)
class ShortTermMemoryServiceImplTest {

    private static final long USER_ID = 1L;

    private static final long AGENT_ID = 5L;

    private static final String GLOBAL_KEY = "session:global:" + USER_ID;

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Mock
    private RedisTemplate<String, String> redisTemplate;

    @Mock
    private HashOperations<String, String, String> hashOperations;

    @Mock
    private ListOperations<String, String> listOperations;

    @Mock
    private AgentMapper agentMapper;

    private ShortTermMemoryServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Agent.class);
    }

    @BeforeEach
    void setUp() {
        service = new ShortTermMemoryServiceImpl(redisTemplate, agentMapper, objectMapper);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private static String globalValue(String content, String source, String at) {
        return "{\"content\":\"" + content + "\",\"source\":\"" + source + "\",\"at\":\"" + at + "\"}";
    }

    private void stubAgentOwned(long count) {
        when(agentMapper.selectCount(any())).thenReturn(count);
    }

    // ---------------------------------------------------------------------
    // 共享短期
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("写入：entry_id 形如 e{13位毫秒}{4位hex}，值 JSON 仅含 content/source/at，并刷新 TTL 1800")
    void createGlobal_entryIdFormatAndTtl() {
        when(redisTemplate.<String, String>opsForHash()).thenReturn(hashOperations);
        when(hashOperations.size(GLOBAL_KEY)).thenReturn(1L);

        GlobalShortTermCreateData data = service.createGlobalShortTerm(
                new GlobalShortTermCreateRequest("用户偏好：先给结论"));

        assertTrue(data.entryId().matches("^e\\d{13}[0-9a-f]{4}$"), "entry_id 格式不符: " + data.entryId());
        assertEquals(1, data.total());
        assertTrue(data.at().matches("^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}\\.\\d{3}Z$"),
                "at 应为 ISO8601 毫秒 UTC: " + data.at());

        ArgumentCaptor<String> valueCaptor = ArgumentCaptor.forClass(String.class);
        verify(hashOperations).put(eq(GLOBAL_KEY), eq(data.entryId()), valueCaptor.capture());
        Map<?, ?> stored = objectMapper.readValue(valueCaptor.getValue(), Map.class);
        assertEquals(List.of("content", "source", "at"), new ArrayList<>(stored.keySet()));
        assertEquals("用户偏好：先给结论", stored.get("content"));
        assertEquals("manual", stored.get("source"));
        assertEquals(data.at(), stored.get("at"));

        verify(redisTemplate).expire(GLOBAL_KEY, 1800L, TimeUnit.SECONDS);
    }

    @Test
    @DisplayName("淘汰：写入后 21 条时按字段名升序删除最旧 1 条，返回 total=20")
    void createGlobal_evictsOldestBeyond20() {
        String base = String.valueOf(1700000000000L);
        List<String> fields = new ArrayList<>();
        for (int i = 0; i < 21; i++) {
            fields.add("e" + base + String.format("%04x", i));
        }
        when(redisTemplate.<String, String>opsForHash()).thenReturn(hashOperations);
        when(hashOperations.size(GLOBAL_KEY)).thenReturn(21L);
        when(hashOperations.keys(GLOBAL_KEY)).thenReturn(new java.util.LinkedHashSet<>(fields));

        GlobalShortTermCreateData data = service.createGlobalShortTerm(
                new GlobalShortTermCreateRequest("第 21 条"));

        assertEquals(20, data.total());
        verify(hashOperations).delete(GLOBAL_KEY, fields.get(0));
    }

    @Test
    @DisplayName("读取：按字段名倒序返回，total=HLEN，ttl_seconds 取 Redis 剩余值")
    void listGlobal_sortedDescAndTtl() {
        Map<String, String> entries = new LinkedHashMap<>();
        entries.put("e1700000000000aaaa", globalValue("旧", "auto_summary", "2026-10-29T01:00:00.000Z"));
        entries.put("e1700000000001bbbb", globalValue("新", "manual", "2026-10-29T02:00:00.000Z"));
        when(redisTemplate.<String, String>opsForHash()).thenReturn(hashOperations);
        when(hashOperations.entries(GLOBAL_KEY)).thenReturn(entries);
        when(redisTemplate.getExpire(GLOBAL_KEY, TimeUnit.SECONDS)).thenReturn(1795L);

        GlobalShortTermListData data = service.listGlobalShortTerm(20);

        assertEquals(2, data.total());
        assertEquals(1795, data.ttlSeconds());
        assertEquals(2, data.items().size());
        assertEquals("新", data.items().get(0).content());
        assertEquals("e1700000000001bbbb", data.items().get(0).entryId());
        assertEquals("manual", data.items().get(0).source());
    }

    @Test
    @DisplayName("空键：返回空数组、total=0、ttl_seconds=-2")
    void listGlobal_emptyKey() {
        when(redisTemplate.<String, String>opsForHash()).thenReturn(hashOperations);
        when(hashOperations.entries(GLOBAL_KEY)).thenReturn(Map.of());
        when(redisTemplate.getExpire(GLOBAL_KEY, TimeUnit.SECONDS)).thenReturn(-2L);

        GlobalShortTermListData data = service.listGlobalShortTerm(20);

        assertTrue(data.items().isEmpty());
        assertEquals(0, data.total());
        assertEquals(-2, data.ttlSeconds());
    }

    @Test
    @DisplayName("limit 钳制：全局最多 20 条（超限按 20 截断）")
    void listGlobal_limitClampedTo20() {
        Map<String, String> entries = new LinkedHashMap<>();
        for (int i = 0; i < 25; i++) {
            entries.put("e" + (1700000000000L + i) + "0000",
                    globalValue("第" + i + "条", "auto_summary", "2026-10-29T01:00:00.000Z"));
        }
        when(redisTemplate.<String, String>opsForHash()).thenReturn(hashOperations);
        when(hashOperations.entries(GLOBAL_KEY)).thenReturn(entries);
        when(redisTemplate.getExpire(GLOBAL_KEY, TimeUnit.SECONDS)).thenReturn(1800L);

        GlobalShortTermListData data = service.listGlobalShortTerm(999);

        assertEquals(20, data.items().size());
        assertEquals(25, data.total());
    }

    @Test
    @DisplayName("非法 JSON：共享短期跳过坏条目，不抛异常")
    void listGlobal_skipsInvalidJson() {
        Map<String, String> entries = new LinkedHashMap<>();
        entries.put("e1700000000000aaaa", "not-a-json");
        entries.put("e1700000000001bbbb", globalValue("正常", "manual", "2026-10-29T02:00:00.000Z"));
        when(redisTemplate.<String, String>opsForHash()).thenReturn(hashOperations);
        when(hashOperations.entries(GLOBAL_KEY)).thenReturn(entries);
        when(redisTemplate.getExpire(GLOBAL_KEY, TimeUnit.SECONDS)).thenReturn(1800L);

        GlobalShortTermListData data = service.listGlobalShortTerm(20);

        assertEquals(1, data.items().size());
        assertEquals("正常", data.items().get(0).content());
    }

    @Test
    @DisplayName("删除单条：字段被删返回 deleted=true；不存在返回 false")
    void deleteGlobal_entry() {
        when(redisTemplate.<String, String>opsForHash()).thenReturn(hashOperations);
        when(hashOperations.delete(GLOBAL_KEY, "e1700000000000aaaa")).thenReturn(1L);

        GlobalShortTermDeleteData deleted = service.deleteGlobalShortTermEntry("e1700000000000aaaa");
        assertTrue(deleted.deleted());
        assertEquals("e1700000000000aaaa", deleted.entryId());

        when(hashOperations.delete(GLOBAL_KEY, "e1700000000000ffff")).thenReturn(0L);
        assertFalse(service.deleteGlobalShortTermEntry("e1700000000000ffff").deleted());
    }

    @Test
    @DisplayName("清空整键：deleted=条目数；空键返回 0 且不执行 DEL")
    void clearGlobal() {
        when(redisTemplate.<String, String>opsForHash()).thenReturn(hashOperations);
        when(hashOperations.size(GLOBAL_KEY)).thenReturn(3L);

        GlobalShortTermClearData data = service.clearGlobalShortTerm();
        assertEquals(3, data.deleted());
        verify(redisTemplate).delete(GLOBAL_KEY);
    }

    @Test
    @DisplayName("清空空键：deleted=0")
    void clearGlobal_empty() {
        when(redisTemplate.<String, String>opsForHash()).thenReturn(hashOperations);
        when(hashOperations.size(GLOBAL_KEY)).thenReturn(0L);

        assertEquals(0, service.clearGlobalShortTerm().deleted());
    }

    // ---------------------------------------------------------------------
    // 私有短期
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("SCAN 合并：两个工作区键合并后按 at 倒序，ttl 取最大值，total 为合并总数")
    void listAgent_scanMergeAndSort() throws Exception {
        String keyA = "session:agent:1:5:ws:aaaaaaaaaaaa";
        String keyB = "session:agent:1:5:ws:bbbbbbbbbbbb";
        stubAgentOwned(1L);
        Cursor<String> cursor = mockCursor(List.of(keyA, keyB));
        when(redisTemplate.scan(any(ScanOptions.class))).thenReturn(cursor);
        when(redisTemplate.opsForList()).thenReturn(listOperations);
        when(listOperations.range(keyA, 0, -1)).thenReturn(List.of(
                "{\"role\":\"user\",\"content\":\"A1\",\"at\":\"2026-10-29T01:00:00.000Z\"}"));
        when(listOperations.range(keyB, 0, -1)).thenReturn(List.of(
                "{\"role\":\"assistant\",\"content\":\"B1\",\"at\":\"2026-10-29T03:00:00.000Z\"}",
                "{\"role\":\"user\",\"content\":\"B2\",\"at\":\"2026-10-29T02:00:00.000Z\"}"));
        when(redisTemplate.getExpire(keyA, TimeUnit.SECONDS)).thenReturn(1700L);
        when(redisTemplate.getExpire(keyB, TimeUnit.SECONDS)).thenReturn(1790L);

        AgentShortTermListData data = service.listAgentShortTerm(AGENT_ID, 20);

        assertEquals(3, data.total());
        assertEquals(1790, data.ttlSeconds());
        assertEquals(3, data.items().size());
        assertEquals("B1", data.items().get(0).content());
        assertEquals("bbbbbbbbbbbb", data.items().get(0).workspaceDigest());
        assertEquals("B2", data.items().get(1).content());
        assertEquals("A1", data.items().get(2).content());
        assertEquals("aaaaaaaaaaaa", data.items().get(2).workspaceDigest());
    }

    @Test
    @DisplayName("私有短期：无键时返回空数组、total=0、ttl_seconds=-2")
    void listAgent_empty() {
        stubAgentOwned(1L);
        Cursor<String> cursor = mockCursor(List.of());
        when(redisTemplate.scan(any(ScanOptions.class))).thenReturn(cursor);

        AgentShortTermListData data = service.listAgentShortTerm(AGENT_ID, 20);

        assertTrue(data.items().isEmpty());
        assertEquals(0, data.total());
        assertEquals(-2, data.ttlSeconds());
    }

    @Test
    @DisplayName("私有短期：limit 钳制为最多 50 条")
    void listAgent_limitClampedTo50() {
        String key = "session:agent:1:5:ws:cccccccccccc";
        stubAgentOwned(1L);
        Cursor<String> cursor = mockCursor(List.of(key));
        when(redisTemplate.scan(any(ScanOptions.class))).thenReturn(cursor);
        when(redisTemplate.opsForList()).thenReturn(listOperations);
        List<String> elements = new ArrayList<>();
        for (int i = 0; i < 60; i++) {
            elements.add("{\"role\":\"user\",\"content\":\"第" + i + "条\",\"at\":\"2026-10-29T00:00:"
                    + String.format("%02d", i % 60) + ".000Z\"}");
        }
        when(listOperations.range(key, 0, -1)).thenReturn(elements);
        when(redisTemplate.getExpire(key, TimeUnit.SECONDS)).thenReturn(1800L);

        AgentShortTermListData data = service.listAgentShortTerm(AGENT_ID, 999);

        assertEquals(60, data.total());
        assertEquals(50, data.items().size());
    }

    @Test
    @DisplayName("私有短期：非法 JSON 降级为 system/原文，不抛异常")
    void listAgent_invalidJsonDegraded() {
        String key = "session:agent:1:5:ws:dddddddddddd";
        stubAgentOwned(1L);
        Cursor<String> cursor = mockCursor(List.of(key));
        when(redisTemplate.scan(any(ScanOptions.class))).thenReturn(cursor);
        when(redisTemplate.opsForList()).thenReturn(listOperations);
        when(listOperations.range(key, 0, -1)).thenReturn(List.of("裸文本"));
        when(redisTemplate.getExpire(key, TimeUnit.SECONDS)).thenReturn(1800L);

        AgentShortTermListData data = service.listAgentShortTerm(AGENT_ID, 20);

        assertEquals(1, data.items().size());
        assertEquals("system", data.items().get(0).role());
        assertEquals("裸文本", data.items().get(0).content());
    }

    @Test
    @DisplayName("私有短期：传 session_id 时只读会话键，不 SCAN 合并")
    void listAgentBySession_readsSessionKeyOnly() {
        String key = "session:agent:1:5:s:sess-1";
        stubAgentOwned(1L);
        when(redisTemplate.opsForList()).thenReturn(listOperations);
        when(listOperations.range(key, 0, -1)).thenReturn(List.of(
                "{\"role\":\"user\",\"content\":\"第一句\",\"at\":\"2026-10-29T00:00:01.000Z\"}",
                "{\"role\":\"assistant\",\"content\":\"第二句\",\"at\":\"2026-10-29T00:00:02.000Z\"}"));
        when(redisTemplate.getExpire(key, TimeUnit.SECONDS)).thenReturn(1800L);

        AgentShortTermListData data = service.listAgentShortTerm(AGENT_ID, 20, "sess-1");

        assertEquals(2, data.total());
        assertEquals("assistant", data.items().get(0).role());
        assertNull(data.items().get(0).workspaceDigest());
        verify(redisTemplate, never()).scan(any(ScanOptions.class));
    }

    @Test
    @DisplayName("清空私有短期：返回删除键数与条目总数")
    void clearAgent() {
        String keyA = "session:agent:1:5:ws:aaaaaaaaaaaa";
        String keyB = "session:agent:1:5:ws:bbbbbbbbbbbb";
        stubAgentOwned(1L);
        Cursor<String> cursor = mockCursor(List.of(keyA, keyB));
        when(redisTemplate.scan(any(ScanOptions.class))).thenReturn(cursor);
        when(redisTemplate.opsForList()).thenReturn(listOperations);
        when(listOperations.size(keyA)).thenReturn(2L);
        when(listOperations.size(keyB)).thenReturn(3L);
        when(redisTemplate.delete(keyA)).thenReturn(true);
        when(redisTemplate.delete(keyB)).thenReturn(true);

        var data = service.clearAgentShortTerm(AGENT_ID);

        assertEquals(2, data.deletedKeys());
        assertEquals(5, data.deletedItems());
    }

    @Test
    @DisplayName("越权：Agent 不属于当前用户（含不存在）→ 40401")
    void listAgent_notOwned() {
        stubAgentOwned(0L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.listAgentShortTerm(AGENT_ID, 20));

        assertEquals(40401, ex.getCode());
    }

    @Test
    @DisplayName("越权：清空他人 Agent 私有短期 → 40401，且不触碰 Redis")
    void clearAgent_notOwned() {
        stubAgentOwned(0L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.clearAgentShortTerm(AGENT_ID));

        assertEquals(40401, ex.getCode());
        verify(redisTemplate, Mockito.never()).scan(any(ScanOptions.class));
    }

    // ---------------------------------------------------------------------
    // 工具
    // ---------------------------------------------------------------------

    @SuppressWarnings("unchecked")
    private Cursor<String> mockCursor(List<String> keys) {
        Cursor<String> cursor = Mockito.mock(Cursor.class);
        Boolean[] hasNext = new Boolean[keys.size() + 1];
        for (int i = 0; i < keys.size(); i++) {
            hasNext[i] = Boolean.TRUE;
        }
        hasNext[keys.size()] = Boolean.FALSE;
        when(cursor.hasNext()).thenReturn(hasNext[0], java.util.Arrays.copyOfRange(hasNext, 1, hasNext.length));
        if (!keys.isEmpty()) {
            when(cursor.next()).thenReturn(keys.get(0),
                    keys.subList(1, keys.size()).toArray(new String[0]));
        }
        return cursor;
    }
}
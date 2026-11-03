package com.verbot.memory.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.memory.dto.request.GlobalShortTermCreateRequest;
import com.verbot.memory.dto.response.AgentShortTermClearData;
import com.verbot.memory.dto.response.AgentShortTermItem;
import com.verbot.memory.dto.response.AgentShortTermListData;
import com.verbot.memory.dto.response.GlobalShortTermClearData;
import com.verbot.memory.dto.response.GlobalShortTermCreateData;
import com.verbot.memory.dto.response.GlobalShortTermDeleteData;
import com.verbot.memory.dto.response.GlobalShortTermItem;
import com.verbot.memory.dto.response.GlobalShortTermListData;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.data.redis.core.Cursor;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.data.redis.core.ScanOptions;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.TimeUnit;

/**
 * 短期记忆服务实现：Java 直读直写 Redis（P3 §4.1 边界四：不经过 Python）。
 *
 * <p>键与值格式严格对齐 {@code doc/电子规划/p3/P3落地设计.md §3.4}：
 * <ul>
 *   <li>共享短期 {@code session:global:{user_id}}：Hash，字段名 {@code e{13位毫秒}{4位hex}}（等宽，
 *       字典序即时间序），字段值 {@code {"content":"…","source":"auto_summary"|"manual","at":"ISO8601ms"}}，
 *       每次写入刷新 {@code EXPIRE 1800}，超过 20 条按字段名升序删最旧；</li>
 *   <li>私有短期 {@code session:agent:{user_id}:{agent_id}:ws:{digest}}：List（Python 写入，
 *       元素 {@code {"role","content","at"}}），Java 侧 SCAN 前缀 + LRANGE 合并后按 {@code at} 倒序。</li>
 * </ul>
 *
 * <p>容错：Redis 中个别值非法 JSON 时降级（共享跳过该条、私有降级为 system/原文），不抛 500。</p>
 */
@Service
public class ShortTermMemoryServiceImpl implements ShortTermMemoryService {

    private static final Logger log = LoggerFactory.getLogger(ShortTermMemoryServiceImpl.class);

    private static final String GLOBAL_KEY_PREFIX = "session:global:";

    private static final String AGENT_KEY_PREFIX = "session:agent:";

    private static final String WORKSPACE_SEGMENT = ":ws:";

    /** 会话键中 {@code :s:} 之后的段的构造前缀（键形如 {@code ...:s:{session_id}}）。 */
    private static final String SESSION_KEY_SEGMENT = "s:";

    private static final Comparator<String> AT_DESC =
            Comparator.nullsLast(Comparator.<String>reverseOrder());

    private static final String SOURCE_MANUAL = "manual";

    private static final String ROLE_FALLBACK = "system";

    private static final long TTL_SECONDS = 1800L;

    private static final int GLOBAL_MAX_ENTRIES = 20;

    private static final int DEFAULT_LIMIT = 20;

    private static final int GLOBAL_MAX_LIMIT = 20;

    private static final int AGENT_MAX_LIMIT = 50;

    /** SCAN 每批建议条数（服务端仅提示，不影响正确性）。 */
    private static final long SCAN_BATCH = 100L;

    /** SCAN 累积键数上限，防止异常数据导致长循环。 */
    private static final int SCAN_MAX_KEYS = 500;

    private static final DateTimeFormatter ISO_MS_UTC =
            DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC);

    private final RedisTemplate<String, String> redisTemplate;

    private final AgentMapper agentMapper;

    private final ObjectMapper objectMapper;

    public ShortTermMemoryServiceImpl(@Qualifier("verbotRedisTemplate") RedisTemplate<String, String> redisTemplate,
                                      AgentMapper agentMapper,
                                      ObjectMapper objectMapper) {
        this.redisTemplate = redisTemplate;
        this.agentMapper = agentMapper;
        this.objectMapper = objectMapper;
    }

    // ---------------------------------------------------------------------
    // 共享短期
    // ---------------------------------------------------------------------

    @Override
    public GlobalShortTermListData listGlobalShortTerm(int limit) {
        long userId = requireLoginUserId();
        int size = clamp(limit, GLOBAL_MAX_LIMIT);
        String key = globalKey(userId);

        Map<String, String> entries = redisTemplate.<String, String>opsForHash().entries(key);
        int total = entries.size();
        List<GlobalShortTermItem> items = entries.entrySet().stream()
                .sorted(Map.Entry.<String, String>comparingByKey().reversed())
                .limit(size)
                .map(entry -> toGlobalItem(entry.getKey(), entry.getValue()))
                .filter(item -> item != null)
                .toList();
        return new GlobalShortTermListData(items, total, expireSeconds(key));
    }

    @Override
    public GlobalShortTermCreateData createGlobalShortTerm(GlobalShortTermCreateRequest request) {
        long userId = requireLoginUserId();
        String key = globalKey(userId);
        String entryId = nextEntryId();
        String at = ISO_MS_UTC.format(Instant.now());

        Map<String, String> value = new LinkedHashMap<>();
        value.put("content", request.content());
        value.put("source", SOURCE_MANUAL);
        value.put("at", at);
        String json;
        try {
            json = objectMapper.writeValueAsString(value);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "短期记忆序列化失败");
        }

        redisTemplate.opsForHash().put(key, entryId, json);
        redisTemplate.expire(key, TTL_SECONDS, TimeUnit.SECONDS);
        int total = evictOldestIfNeeded(key);
        return new GlobalShortTermCreateData(entryId, at, total);
    }

    @Override
    public GlobalShortTermDeleteData deleteGlobalShortTermEntry(String entryId) {
        long userId = requireLoginUserId();
        String key = globalKey(userId);
        Long removed = redisTemplate.opsForHash().delete(key, entryId);
        return new GlobalShortTermDeleteData(entryId, removed != null && removed > 0);
    }

    @Override
    public GlobalShortTermClearData clearGlobalShortTerm() {
        long userId = requireLoginUserId();
        String key = globalKey(userId);
        Long size = redisTemplate.<String, String>opsForHash().size(key);
        int deleted = size == null ? 0 : size.intValue();
        if (deleted > 0) {
            redisTemplate.delete(key);
        }
        return new GlobalShortTermClearData(deleted);
    }

    // ---------------------------------------------------------------------
    // 私有短期（只读 + 清空）
    // ---------------------------------------------------------------------

    @Override
    public AgentShortTermListData listAgentShortTerm(long agentId, int limit) {
        return listAgentShortTerm(agentId, limit, null);
    }

    @Override
    public AgentShortTermListData listAgentShortTerm(long agentId, int limit, String sessionId) {
        long userId = requireLoginUserId();
        ensureAgentOwned(userId, agentId);
        int size = clamp(limit, AGENT_MAX_LIMIT);

        if (StringUtils.hasText(sessionId)) {
            return listAgentSessionShortTerm(userId, agentId, sessionId.trim(), size);
        }

        List<String> keys = scanAgentKeys(userId, agentId);
        if (keys.isEmpty()) {
            return new AgentShortTermListData(List.of(), 0, -2);
        }

        List<AgentShortTermItem> merged = new ArrayList<>();
        int maxTtl = -2;
        for (String key : keys) {
            int ttl = expireSeconds(key);
            maxTtl = Math.max(maxTtl, ttl);
            List<String> raw = redisTemplate.opsForList().range(key, 0, -1);
            if (raw == null || raw.isEmpty()) {
                continue;
            }
            String digest = workspaceDigest(key);
            for (String element : raw) {
                merged.add(toAgentItem(element, digest));
            }
        }

        int total = merged.size();
        List<AgentShortTermItem> items = merged.stream()
                .sorted(Comparator.comparing(AgentShortTermItem::at, AT_DESC))
                .limit(size)
                .toList();
        return new AgentShortTermListData(items, total, maxTtl);
    }

    /** 按会话键精确读取（P4.5 §7.3）：键无工作区段，{@code workspace_digest} 置空。 */
    private AgentShortTermListData listAgentSessionShortTerm(long userId, long agentId,
                                                             String sessionId, int size) {
        String key = agentKeyPrefix(userId, agentId) + SESSION_KEY_SEGMENT + sessionId;
        List<String> raw = redisTemplate.opsForList().range(key, 0, -1);
        if (raw == null || raw.isEmpty()) {
            return new AgentShortTermListData(List.of(), 0, -2);
        }
        List<AgentShortTermItem> items = raw.stream()
                .map(element -> toAgentItem(element, null))
                .sorted(Comparator.comparing(AgentShortTermItem::at, AT_DESC))
                .limit(size)
                .toList();
        return new AgentShortTermListData(items, raw.size(), expireSeconds(key));
    }

    @Override
    public AgentShortTermClearData clearAgentShortTerm(long agentId) {
        long userId = requireLoginUserId();
        ensureAgentOwned(userId, agentId);

        List<String> keys = scanAgentKeys(userId, agentId);
        int deletedKeys = 0;
        int deletedItems = 0;
        for (String key : keys) {
            Long length = redisTemplate.opsForList().size(key);
            if (length != null) {
                deletedItems += length.intValue();
            }
            Boolean removed = redisTemplate.delete(key);
            if (Boolean.TRUE.equals(removed)) {
                deletedKeys++;
            }
        }
        return new AgentShortTermClearData(deletedKeys, deletedItems);
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    /** 归属校验：Agent 不存在或不属于当前用户 → 404（业务码 40401，按 T31 契约）。 */
    private void ensureAgentOwned(long userId, long agentId) {
        long owned = agentMapper.selectCount(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId));
        if (owned == 0) {
            throw new BusinessException(ResultCode.NOT_FOUND, "Agent 不存在");
        }
    }

    private static String globalKey(long userId) {
        return GLOBAL_KEY_PREFIX + userId;
    }

    /** 字段名 {@code e{13位毫秒}{4位小写hex}}：等宽，字典序即时间序。 */
    private static String nextEntryId() {
        return "e" + System.currentTimeMillis()
                + String.format("%04x", ThreadLocalRandom.current().nextInt(0x10000));
    }

    /** 写入后按字段名升序淘汰，保证 Hash 内不超过 20 条；返回淘汰后的条数。 */
    private int evictOldestIfNeeded(String key) {
        Long size = redisTemplate.<String, String>opsForHash().size(key);
        if (size == null) {
            return 0;
        }
        int excess = size.intValue() - GLOBAL_MAX_ENTRIES;
        if (excess > 0) {
            Set<String> fields = redisTemplate.<String, String>opsForHash().keys(key);
            List<String> ordered = fields.stream().sorted().toList();
            Object[] stale = ordered.subList(0, Math.min(excess, ordered.size())).toArray();
            redisTemplate.opsForHash().delete(key, stale);
            return size.intValue() - stale.length;
        }
        return size.intValue();
    }

    private static int clamp(int limit, int max) {
        if (limit < 1) {
            return DEFAULT_LIMIT;
        }
        return Math.min(limit, max);
    }

    /** 剩余存活秒数（-1=未设置过期，-2=键不存在），与契约 ttl_seconds 语义一致。 */
    private int expireSeconds(String key) {
        Long ttl = redisTemplate.getExpire(key, TimeUnit.SECONDS);
        return ttl == null ? -2 : ttl.intValue();
    }

    /** 私有短期的键前缀：{@code session:agent:{user_id}:{agent_id}:}（§7.3 的公共前缀不变）。 */
    private static String agentKeyPrefix(long userId, long agentId) {
        return AGENT_KEY_PREFIX + userId + ":" + agentId + ":";
    }

    private List<String> scanAgentKeys(long userId, long agentId) {
        String match = AGENT_KEY_PREFIX + userId + ":" + agentId + WORKSPACE_SEGMENT + "*";
        ScanOptions options = ScanOptions.scanOptions().match(match).count(SCAN_BATCH).build();
        List<String> keys = new ArrayList<>();
        try (Cursor<String> cursor = redisTemplate.scan(options)) {
            while (cursor.hasNext()) {
                keys.add(cursor.next());
                if (keys.size() >= SCAN_MAX_KEYS) {
                    log.warn("私有短期键数超过上限 {}，已截断（user={}, agent={}）", SCAN_MAX_KEYS, userId, agentId);
                    break;
                }
            }
        }
        return keys;
    }

    private static String workspaceDigest(String key) {
        int index = key.lastIndexOf(WORKSPACE_SEGMENT);
        return index < 0 ? null : key.substring(index + WORKSPACE_SEGMENT.length());
    }

    private GlobalShortTermItem toGlobalItem(String entryId, String json) {
        try {
            Map<?, ?> map = objectMapper.readValue(json, Map.class);
            Object content = map.get("content");
            Object source = map.get("source");
            Object at = map.get("at");
            return new GlobalShortTermItem(
                    entryId,
                    content == null ? null : String.valueOf(content),
                    source == null ? null : String.valueOf(source),
                    at == null ? null : String.valueOf(at));
        } catch (RuntimeException e) {
            log.warn("共享短期条目 JSON 解析失败，已跳过：entryId={}", entryId);
            return null;
        }
    }

    private AgentShortTermItem toAgentItem(String json, String digest) {
        try {
            Map<?, ?> map = objectMapper.readValue(json, Map.class);
            Object role = map.get("role");
            Object content = map.get("content");
            Object at = map.get("at");
            return new AgentShortTermItem(
                    role == null ? ROLE_FALLBACK : String.valueOf(role),
                    content == null ? null : String.valueOf(content),
                    at == null ? null : String.valueOf(at),
                    digest);
        } catch (RuntimeException e) {
            log.warn("私有短期元素 JSON 解析失败，降级为原文（digest={}）", digest);
            return new AgentShortTermItem(ROLE_FALLBACK, json, null, digest);
        }
    }
}
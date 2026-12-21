package com.verbot.learning.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 学习适应运行时覆盖（LA-15 自动降级）。
 *
 * <p>Redis 键 {@code learning:runtime:override}（与 Python 侧
 * {@code app/core/learning.py::RUNTIME_OVERRIDE_KEY} 一致）：
 * Java 作业写入 {@code {"utility_rerank_mode":"shadow","hybrid_mode":"shadow",...}} 后，
 * Python 召回在 enforce 模式下立即按 shadow 行为执行（仍注入基线 + 记录对比）；
 * 覆盖持久保留，需运维通过内部端点 {@code POST /api/v1/callback/learning/runtime/reset}
 * 或删除 Redis 键人工恢复。</p>
 */
@Service
public class LearningRuntimeStateService {

    private static final Logger log = LoggerFactory.getLogger(LearningRuntimeStateService.class);

    public static final String RUNTIME_OVERRIDE_KEY = "learning:runtime:override";

    private static final DateTimeFormatter ISO = DateTimeFormatter.ISO_LOCAL_DATE_TIME;

    private final StringRedisTemplate redisTemplate;

    private final ObjectMapper objectMapper;

    public LearningRuntimeStateService(StringRedisTemplate redisTemplate, ObjectMapper objectMapper) {
        this.redisTemplate = redisTemplate;
        this.objectMapper = objectMapper;
    }

    /** 读取当前运行时降级覆盖；不存在/Redis 故障返回空 Map（fail-soft）。 */
    public Map<String, Object> getOverride() {
        try {
            String raw = redisTemplate.opsForValue().get(RUNTIME_OVERRIDE_KEY);
            if (raw == null || raw.isBlank()) {
                return Map.of();
            }
            Object parsed = objectMapper.readValue(raw, Map.class);
            if (!(parsed instanceof Map<?, ?> map)) {
                return Map.of();
            }
            Map<String, Object> result = new LinkedHashMap<>();
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                if (entry.getKey() != null) {
                    result.put(String.valueOf(entry.getKey()), entry.getValue());
                }
            }
            return result;
        } catch (RuntimeException e) {
            log.warn("读取学习运行时覆盖失败（按未降级处理）：{}", e.getClass().getSimpleName());
            return Map.of();
        }
    }

    /** 写入降级覆盖（utility/hybrid 均切回 shadow；无 TTL，需人工恢复）。 */
    public Map<String, Object> applyDegrade(String reason, Map<String, Object> metrics) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("utility_rerank_mode", "shadow");
        payload.put("hybrid_mode", "shadow");
        payload.put("reason", reason == null ? "unknown" : reason);
        payload.put("degraded_at", LocalDateTime.now().format(ISO));
        payload.put("metrics", metrics == null ? Map.of() : metrics);
        try {
            redisTemplate.opsForValue().set(RUNTIME_OVERRIDE_KEY, objectMapper.writeValueAsString(payload));
        } catch (RuntimeException e) {
            log.error("写入学习运行时降级覆盖失败：{}", e.getClass().getSimpleName());
            throw e;
        }
        return payload;
    }

    /** 人工恢复：清除运行时覆盖（Python 将在下次召回刷新后回到配置模式）。 */
    public boolean reset() {
        try {
            Boolean deleted = redisTemplate.delete(RUNTIME_OVERRIDE_KEY);
            return Boolean.TRUE.equals(deleted);
        } catch (RuntimeException e) {
            log.warn("清除学习运行时覆盖失败：{}", e.getClass().getSimpleName());
            return false;
        }
    }

    /** 当前时间 ISO 文本（测试/审计辅助）。 */
    public static String nowIso() {
        return LocalDateTime.now(ZoneOffset.UTC).format(ISO);
    }
}

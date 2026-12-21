package com.verbot.learning.repository;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Map;

/**
 * LA-13 可选图谱：{@code memory_relations} 数据访问（Java 唯一读写）。
 *
 * <p>只做 1 跳扩展所需的最小查询：按种子记忆取关系实体，再在
 * {@code agent_memories}/{@code global_memories} 用 {@code LOCATE(entity, content) > 0}
 * 查找同实体的其它可见记忆。不引入图数据库、不做多跳推理。</p>
 */
@Repository
public class MemoryRelationRepository {

    /** 单次实体匹配每表最多读取行数（防止大表全扫）。 */
    private static final int MAX_ENTITY_QUERY_ROWS = 500;

    /** 单次种子关系最多读取行数。 */
    private static final int MAX_SEED_RELATION_ROWS = 200;

    private final JdbcTemplate jdbcTemplate;

    public MemoryRelationRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public record SourceRelationRow(String subject, String relation, String object,
                                    String sourceMemoryType, long sourceMemoryId,
                                    BigDecimal confidence) {
    }

    public record MemoryContentRow(long id, String content) {
    }

    /** 幂等写入：命中唯一键返回 0（重复关系计入 skipped）。 */
    public int insertIgnore(long userId, long agentId, String subject, String relation, String object,
                            String sourceMemoryType, long sourceMemoryId, BigDecimal confidence) {
        String sql = "INSERT IGNORE INTO memory_relations "
                + "(user_id, agent_id, subject, relation, object, source_memory_type, source_memory_id, confidence) "
                + "VALUES (?, ?, ?, ?, ?, ?, ?, ?)";
        return jdbcTemplate.update(sql, userId, agentId, subject, relation, object,
                sourceMemoryType, sourceMemoryId, confidence);
    }

    /** 私有记忆归属/可见性校验（来源记忆必须属于该用户与 Agent 且未删除）。 */
    public boolean existsAgentMemory(long userId, long agentId, long memoryId) {
        String sql = "SELECT COUNT(*) FROM agent_memories "
                + "WHERE id = ? AND user_id = ? AND agent_id = ? AND is_deleted = 0";
        Integer count = jdbcTemplate.queryForObject(sql, Integer.class, memoryId, userId, agentId);
        return count != null && count > 0;
    }

    /** 共享记忆归属/可见性校验（必须属于该用户、未删除且已审核通过）。 */
    public boolean existsGlobalMemory(long userId, long memoryId) {
        String sql = "SELECT COUNT(*) FROM global_memories "
                + "WHERE id = ? AND user_id = ? AND is_deleted = 0 AND review_status = 'approved'";
        Integer count = jdbcTemplate.queryForObject(sql, Integer.class, memoryId, userId);
        return count != null && count > 0;
    }

    /** 取种子记忆关联的关系行（1 跳起点）。 */
    public List<SourceRelationRow> findSeedRelations(long userId, long agentId,
                                                     Map<String, List<Long>> seedIdsByType) {
        if (seedIdsByType == null || seedIdsByType.isEmpty()) {
            return List.of();
        }
        List<Object> args = new ArrayList<>();
        List<String> clauses = new ArrayList<>();
        args.add(userId);
        args.add(agentId);
        for (String type : new String[]{"agent_memory", "global_memory"}) {
            List<Long> ids = seedIdsByType.get(type);
            if (ids == null || ids.isEmpty()) {
                continue;
            }
            clauses.add("(source_memory_type = ? AND source_memory_id IN (" + placeholders(ids.size()) + "))");
            args.add(type);
            args.addAll(ids);
        }
        if (clauses.isEmpty()) {
            return List.of();
        }
        String sql = "SELECT subject, relation, object, source_memory_type, source_memory_id, confidence "
                + "FROM memory_relations WHERE user_id = ? AND agent_id = ? AND ("
                + String.join(" OR ", clauses) + ") ORDER BY confidence DESC, id DESC LIMIT "
                + MAX_SEED_RELATION_ROWS;
        return jdbcTemplate.query(sql, (rs, rowNum) -> new SourceRelationRow(
                rs.getString("subject"),
                rs.getString("relation"),
                rs.getString("object"),
                rs.getString("source_memory_type"),
                rs.getLong("source_memory_id"),
                rs.getBigDecimal("confidence")), args.toArray());
    }

    /** 在私有记忆表中查找包含任一实体词的可见记忆（排除种子自身与已删除）。 */
    public List<MemoryContentRow> findAgentMemoriesContaining(long userId, long agentId,
                                                              List<String> entities,
                                                              Collection<Long> excludeIds) {
        return findContaining("agent_memories", userId, agentId, entities, excludeIds, true);
    }

    /** 在共享记忆表中查找包含任一实体词的已审核可见记忆（排除种子自身与已删除）。 */
    public List<MemoryContentRow> findGlobalMemoriesContaining(long userId, List<String> entities,
                                                               Collection<Long> excludeIds) {
        return findContaining("global_memories", userId, null, entities, excludeIds, false);
    }

    private List<MemoryContentRow> findContaining(String table, long userId, Long agentId,
                                                  List<String> entities, Collection<Long> excludeIds,
                                                  boolean agentScoped) {
        if (entities == null || entities.isEmpty()) {
            return List.of();
        }
        List<Object> args = new ArrayList<>();
        StringBuilder sql = new StringBuilder("SELECT id, content FROM ").append(table)
                .append(" WHERE user_id = ? AND is_deleted = 0");
        args.add(userId);
        if (agentScoped) {
            sql.append(" AND agent_id = ?");
            args.add(agentId);
        } else {
            sql.append(" AND review_status = 'approved'");
        }
        List<String> locateClauses = new ArrayList<>();
        for (int i = 0; i < entities.size(); i++) {
            locateClauses.add("LOCATE(?, content) > 0");
        }
        sql.append(" AND (").append(String.join(" OR ", locateClauses)).append(")");
        args.addAll(entities);
        if (excludeIds != null && !excludeIds.isEmpty()) {
            sql.append(" AND id NOT IN (").append(placeholders(excludeIds.size())).append(")");
            args.addAll(excludeIds);
        }
        sql.append(" ORDER BY updated_at DESC, id DESC LIMIT ").append(MAX_ENTITY_QUERY_ROWS);
        return jdbcTemplate.query(sql.toString(), (rs, rowNum) -> new MemoryContentRow(
                rs.getLong("id"), rs.getString("content")), args.toArray());
    }

    private static String placeholders(int count) {
        StringBuilder builder = new StringBuilder();
        for (int i = 0; i < count; i++) {
            if (i > 0) {
                builder.append(", ");
            }
            builder.append('?');
        }
        return builder.toString();
    }
}

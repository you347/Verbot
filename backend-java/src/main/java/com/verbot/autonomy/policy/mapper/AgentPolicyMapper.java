package com.verbot.autonomy.policy.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.autonomy.policy.entity.AgentPolicy;

import org.apache.ibatis.annotations.Delete;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.util.List;

/**
 * {@code agent_policies} 数据访问（K-J2，user scope）。
 *
 * <p>{@code uk_agent_policies_scope(user_id, scope_type, scope_id)} 对 NULL 不判重，
 * user 作用域可能出现多条 NULL 行（K-C 实测）；服务层在事务内先锁 {@code users} 行，
 * 再锁定读全部 user 作用域行，保留最小 id 并删除多余行（{@link #deleteUserScopesExcept}）。</p>
 */
public interface AgentPolicyMapper extends BaseMapper<AgentPolicy> {

    /** 锁用户行（user scope 单行/并发的串行化点）。 */
    @Select("SELECT id FROM users WHERE id = #{userId} FOR UPDATE")
    Long lockUser(@Param("userId") long userId);

    /** 读取 user 作用域策略（不存在返回 null；重复行取最小 id）。 */
    @Select("SELECT * FROM agent_policies WHERE user_id = #{userId}"
            + " AND scope_type = 'user' AND scope_id IS NULL ORDER BY id ASC LIMIT 1")
    AgentPolicy selectUserScope(@Param("userId") long userId);

    /** 锁定读全部 user 作用域行（PUT 临界区；含历史重复行）。 */
    @Select("SELECT * FROM agent_policies WHERE user_id = #{userId}"
            + " AND scope_type = 'user' AND scope_id IS NULL ORDER BY id ASC FOR UPDATE")
    List<AgentPolicy> selectUserScopesForUpdate(@Param("userId") long userId);

    /** 清理历史重复 user 作用域行（保留 keepId）。 */
    @Delete("DELETE FROM agent_policies WHERE user_id = #{userId}"
            + " AND scope_type = 'user' AND scope_id IS NULL AND id <> #{keepId}")
    int deleteUserScopesExcept(@Param("userId") long userId, @Param("keepId") long keepId);

    /** 整体替换（乐观锁：expectedVersion 不符时影响 0 行）。 */
    @Update("UPDATE agent_policies SET autonomy_level = #{autonomyLevel},"
            + " allowed_tools_json = #{allowedToolsJson}, budget_json = #{budgetJson},"
            + " dnd_json = #{dndJson}, enabled = #{enabled}, version = version + 1"
            + " WHERE id = #{id} AND user_id = #{userId} AND version = #{expectedVersion}")
    int updateUserScope(@Param("id") long id,
                        @Param("userId") long userId,
                        @Param("expectedVersion") int expectedVersion,
                        @Param("autonomyLevel") String autonomyLevel,
                        @Param("allowedToolsJson") String allowedToolsJson,
                        @Param("budgetJson") String budgetJson,
                        @Param("dndJson") String dndJson,
                        @Param("enabled") boolean enabled);
}
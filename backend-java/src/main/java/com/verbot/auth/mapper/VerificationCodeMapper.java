package com.verbot.auth.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.auth.entity.VerificationCode;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;

/**
 * 验证码表 Mapper。
 *
 * <p>用途：verification_codes 表的 MyBatis-Plus 数据访问入口，支撑
 * {@link com.verbot.auth.service.VerificationCodeService} 的签发与校验。</p>
 *
 * <p>说明：由 {@code @MapperScan("com.verbot.**.mapper")} 统一扫描注册。</p>
 */
public interface VerificationCodeMapper extends BaseMapper<VerificationCode> {

    /**
     * 原子核销未使用的验证码（条件更新，返回 1 表示本次请求成功占用）。
     * 并发校验同一验证码时只有一个请求能更新成功，防止重放。
     */
    @Update("UPDATE verification_codes SET used = 1, used_at = #{usedAt} "
            + "WHERE id = #{id} AND used = 0")
    int consumeIfUnused(@Param("id") Long id, @Param("usedAt") LocalDateTime usedAt);

    /**
     * 原子累计一次失败次数；达到上限时同时标记作废。
     */
    @Update("UPDATE verification_codes SET attempts = attempts + 1, "
            + "used_at = CASE WHEN attempts + 1 >= #{maxAttempts} THEN #{now} ELSE used_at END, "
            + "used = CASE WHEN attempts + 1 >= #{maxAttempts} THEN 1 ELSE used END "
            + "WHERE id = #{id} AND used = 0")
    int recordFailure(@Param("id") Long id,
                      @Param("maxAttempts") int maxAttempts,
                      @Param("now") LocalDateTime now);
}
package com.verbot.auth.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.auth.entity.VerificationCode;

/**
 * 验证码表 Mapper。
 *
 * <p>用途：verification_codes 表的 MyBatis-Plus 数据访问入口，支撑
 * {@link com.verbot.auth.service.VerificationCodeService} 的签发与校验。</p>
 *
 * <p>说明：由 {@code @MapperScan("com.verbot.**.mapper")} 统一扫描注册。</p>
 */
public interface VerificationCodeMapper extends BaseMapper<VerificationCode> {
}
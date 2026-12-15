package com.verbot.auth.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.auth.entity.DeviceAuthorization;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;

/**
 * 设备授权码数据访问，表 {@code device_authorizations}（P2.5）。
 */
public interface DeviceAuthorizationMapper extends BaseMapper<DeviceAuthorization> {

    /** 仅对 pending 且未过期的授权码执行确认（条件更新，防止并发覆盖/过期后确认）。 */
    @Update("UPDATE device_authorizations SET user_id = #{userId}, status = 'approved', approved_at = #{now} "
            + "WHERE id = #{id} AND status = 'pending' AND expires_at > #{now}")
    int approveIfPending(@Param("id") Long id,
                         @Param("userId") Long userId,
                         @Param("now") LocalDateTime now);

    /** 仅对 approved 且未过期的授权码执行一次性消费（并发轮询只有一个请求能拿到 Token）。 */
    @Update("UPDATE device_authorizations SET status = 'consumed', consumed_at = #{now} "
            + "WHERE id = #{id} AND status = 'approved' AND expires_at > #{now}")
    int consumeIfApproved(@Param("id") Long id, @Param("now") LocalDateTime now);
}
package com.verbot.auth.service;

import com.verbot.auth.dto.request.DeviceApproveRequest;
import com.verbot.auth.dto.request.DeviceCodeRequest;
import com.verbot.auth.dto.request.DeviceTokenRequest;
import com.verbot.auth.dto.response.DeviceCodeData;
import com.verbot.auth.dto.response.DeviceInfoData;
import com.verbot.auth.dto.response.DeviceTokenData;

/**
 * 设备授权服务（网页端登录 → 授权同步到本地，RFC 8628 设备码流）。
 *
 * <p>契约：{@code contracts/openapi/java-api.yaml} 第二节 auth，
 * {@code /api/v1/auth/device/**}。</p>
 */
public interface DeviceAuthorizationService {

    /** 申请设备授权码（本地客户端调用，免登录）。 */
    DeviceCodeData createDeviceCode(DeviceCodeRequest request);

    /** 网页端确认授权（需已登录，凭当前 Token 绑定 user_code → userId）。 */
    void approve(DeviceApproveRequest request);

    /** 查询授权码状态（网页端展示用，免登录）。 */
    DeviceInfoData info(String userCode);

    /** 本地客户端轮询领取 Token（免登录）。 */
    DeviceTokenData poll(DeviceTokenRequest request);
}
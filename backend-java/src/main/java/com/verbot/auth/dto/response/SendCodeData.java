package com.verbot.auth.dto.response;

/**
 * 发送验证码响应（additive）。
 *
 * <p>{@code localCode} 仅在个人单机部署开启本地验证码通道时返回，便于无短信网关时完成
 * 手机验证码登录/注册；默认关闭且仅手机号场景返回。邮箱通道不返回验证码。</p>
 */
public record SendCodeData(String localCode) {
}
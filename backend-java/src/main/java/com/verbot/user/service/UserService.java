package com.verbot.user.service;

import org.springframework.stereotype.Service;

/**
 * 用户模块服务（空骨架）。
 *
 * <p>用途：承载个人资料与用户设置读写逻辑，对应表 {@code users} 与 {@code user_settings}。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第三节（tag: user）；
 * {@code database/schema.sql} users / user_settings 表定义。</p>
 *
 * <p>TODO(P1)：实现 getSettings / updateSettings / getProfile / updateProfile；
 * user_settings 与 users 一对一，首次读取不存在时按默认值初始化。
 * 本文件为骨架，未包含任何方法或伪造数据。</p>
 */
@Service
public class UserService {
}
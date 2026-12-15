package com.verbot.auth.service;

import com.verbot.auth.enums.VerificationScene;

/**
 * 验证码服务（短信/邮箱通用）。
 *
 * <p>用途：验证码的签发与校验。规则已冻结（doc/架构决策记录.md §十五 第 8 条）：</p>
 * <ul>
 *   <li>6 位数字，有效期 5 分钟；</li>
 *   <li>库内只存 SHA-256 摘要（不存明文）；</li>
 *   <li>校验失败 5 次即作废；</li>
 *   <li>同一 target+scene 60 秒内不可重复发送。</li>
 * </ul>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §十五 第 8 条}、{@code database/schema.sql} verification_codes 表、
 * {@code doc/安全沙箱设计.md §五（API Key 安全策略）}。</p>
 */
public interface VerificationCodeService {

    /**
     * 签发验证码：格式校验 -> 发送间隔校验 -> 生成 6 位码 -> SHA-256 入库 -> 投递发送渠道。
     *
     * @param target   接收方（手机号或邮箱）
     * @param scene    用途（register/login/reset_password/bind_email）
     * @param areaCode 手机号地区码，可为 null（默认 +86）
     * @param sendIp   请求来源 IP，用于风控
     * @throws com.verbot.common.exception.BusinessException 格式错误(40003) 或 发送过频(42901)
     * @return 本地验证码通道开启且为本机请求时返回明文（仅个人单机部署）；否则 null
     */
    String sendCode(String target, VerificationScene scene, String areaCode, String sendIp);

    /**
     * 校验验证码（一次性核销）。
     *
     * <p>校验链：记录存在 -> 未过期 -> 失败次数未达上限 -> SHA-256 摘要匹配。
     * 不匹配时累加失败次数，达到 5 次即作废；匹配成功则标记已使用。</p>
     *
     * @param target 接收方（手机号或邮箱）
     * @param scene  用途
     * @param code   用户提交的 6 位验证码明文
     * @throws com.verbot.common.exception.BusinessException 验证码错误或过期(40002)
     */
    void verifyCode(String target, VerificationScene scene, String code);
}
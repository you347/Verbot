package com.verbot.auth.service;

import com.verbot.auth.enums.TargetType;
import com.verbot.auth.enums.VerificationScene;

/**
 * 验证码投递通道抽象（【新增】类，不触碰既有验证码安全约束）。
 *
 * <p>用途：把 {@link VerificationCodeService} 已生成并入库的验证码明文投递给用户。
 * P1 仅实现邮箱通道（ADR D38）；短信通道属 P3，保持「未实现」并返回明确提示，
 * 绝不提供任何回显验证码的调试后门（ADR D22）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code /api/v1/auth/send-code}；
 * {@code doc/架构决策记录.md} D38（邮箱 P1 / 短信 P3）、D22（禁止回显验证码）。</p>
 */
public interface VerificationCodeSender {

    /**
     * 校验目标类型的投递通道是否可用；不可用则抛出明确业务异常（在验证码入库前调用）。
     *
     * @param targetType 目标类型（PHONE / EMAIL）
     */
    void ensureSupported(TargetType targetType);

    /**
     * 投递验证码明文。
     *
     * <p>安全约束：实现方日志中不得出现验证码明文与完整收件地址（须掩码）。</p>
     *
     * @param target 收件目标（邮箱或手机号）
     * @param code   6 位数字验证码明文
     * @param scene  验证码使用场景
     */
    void send(String target, String code, VerificationScene scene);
}
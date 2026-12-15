package com.verbot.auth.service;

import com.verbot.auth.dto.request.BindEmailRequest;
import com.verbot.auth.dto.request.BindPhoneRequest;
import com.verbot.auth.dto.request.ChangePasswordRequest;
import com.verbot.auth.dto.request.LoginRequest;
import com.verbot.auth.dto.request.RegisterRequest;
import com.verbot.auth.dto.request.ResetPasswordRequest;
import com.verbot.auth.dto.request.SendCodeRequest;
import com.verbot.auth.dto.request.UnbindEmailRequest;
import com.verbot.auth.dto.request.UnbindPhoneRequest;
import com.verbot.auth.dto.response.CheckPhoneData;
import com.verbot.auth.dto.response.LoginData;
import com.verbot.auth.dto.response.RegisterData;
import com.verbot.auth.dto.response.SessionListData;
import com.verbot.auth.dto.response.TokenData;

/**
 * 认证服务。
 *
 * <p>用途：承载 {@code /api/v1/auth/**} 全部 9 个接口的业务逻辑。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第二节（tag: auth）、
 * {@code doc/架构决策记录.md §十五 第 8 条}（已冻结）。</p>
 *
 * <p>实现状态：{@link #sendCode}（委托验证码服务）与 {@link #checkPhone} 已实现；
 * 其余方法为骨架，方法体内标有 TODO(P1) 并抛出统一业务异常，未编造任何返回数据。</p>
 */
public interface AuthService {

    /**
     * 发送验证码（{@code POST /api/v1/auth/send-code}）。
     *
     * @param request 发送请求（target + type + area_code）
     * @param sendIp  请求来源 IP（写入 verification_codes.send_ip）
     * @return 本地验证码通道开启且为手机号时返回明文；否则 null
     */
    String sendCode(SendCodeRequest request, String sendIp);

    /**
     * 注册（{@code POST /api/v1/auth/register}）。
     *
     * <p>流程：手机号与邮箱均不强制绑定；提供手机号时校验手机验证码(type=register)，
     * 否则校验邮箱验证码(type=register) -> username/phone/email 唯一性 ->
     * BCrypt 加密 -> 写入 users（对应验证时间置当前时间）-> 签发 JWT。</p>
     */
    RegisterData register(RegisterRequest request);

    /**
     * 登录（{@code POST /api/v1/auth/login}）。
     *
     * <p>按 method 三选一：password（账号+密码校验）/ phone（手机号+验证码）/
     * email（邮箱+验证码），成功后统一签发 JWT 并更新 last_login_at。</p>
     *
     * @param clientIp 请求来源 IP，用于密码登录失败锁定与限流
     */
    LoginData login(LoginRequest request, String clientIp);

    /**
     * 刷新 Token（{@code POST /api/v1/auth/refresh}）。
     *
     * <p>需携带当前有效 Token；旧 Token 在有效期内可换取新 Token。</p>
     */
    TokenData refreshToken();

    /**
     * 退出当前设备登录（{@code POST /api/v1/auth/logout}）。
     *
     * <p>吊销当前 Token 的服务端会话与刷新凭证。</p>
     */
    void logout();

    /**
     * 修改密码（{@code PUT /api/v1/auth/password}）。
     *
     * <p>需携带当前有效 Token；先校验旧密码，再以 BCrypt 覆盖更新 password_hash。</p>
     */
    void changePassword(ChangePasswordRequest request);

    /**
     * 通过手机号或邮箱验证码重置密码（{@code POST /api/v1/auth/reset-password}）。
     *
     * <p>免登录；手机号或邮箱二选一，校验对应验证码(type=reset_password) 后更新 password_hash。</p>
     */
    void resetPassword(ResetPasswordRequest request);

    /**
     * 绑定邮箱（{@code POST /api/v1/auth/bind-email}）。
     *
     * <p>需携带当前有效 Token；校验邮箱验证码(type=bind_email) 与邮箱唯一性，
     * 成功后写入 email 与 email_verified_at。</p>
     */
    void bindEmail(BindEmailRequest request);

    /**
     * 绑定手机号（{@code POST /api/v1/auth/bind-phone}）。
     *
     * <p>需携带当前有效 Token；校验手机验证码(type=bind_phone) 与手机号唯一性，
     * 成功后写入 phone、area_code 与 phone_verified_at。</p>
     */
    void bindPhone(BindPhoneRequest request);

    /**
     * 解绑手机号（{@code POST /api/v1/auth/unbind-phone}）。
     *
     * <p>需携带当前有效 Token；校验当前绑定手机号的验证码(type=unbind_phone)，
     * 且账号已绑定邮箱（至少保留一种凭证）。</p>
     */
    void unbindPhone(UnbindPhoneRequest request);

    /**
     * 解绑邮箱（{@code POST /api/v1/auth/unbind-email}）。
     *
     * <p>需携带当前有效 Token；校验当前绑定邮箱的验证码(type=unbind_email)，
     * 且账号已绑定手机号（至少保留一种凭证）。</p>
     */
    void unbindEmail(UnbindEmailRequest request);

    /**
     * 列出当前用户的有效登录会话（{@code GET /api/v1/auth/sessions}）。
     */
    SessionListData listSessions();

    /**
     * 踢出指定会话（{@code DELETE /api/v1/auth/sessions/{sessionId}}）。
     */
    void revokeSession(String sessionId);

    /**
     * 下线当前用户全部会话（{@code DELETE /api/v1/auth/sessions}）。
     */
    void revokeAllSessions();

    /**
     * 检查手机号是否已注册（{@code GET /api/v1/auth/check-phone?phone=}）。
     *
     * @param phone    待检查手机号
     * @param clientIp 请求来源 IP，用于按 IP 限流
     * @return {@code registered} 标识该手机号是否已被注册
     */
    CheckPhoneData checkPhone(String phone, String clientIp);

    /**
     * 注销账号（{@code DELETE /api/v1/auth/account}）。
     *
     * <p>软注销：置 is_deleted=1 与 deleted_at，注销后全部关联数据不可见，
     * 保留 30 天后由定时任务物理清除。</p>
     */
    void deleteAccount();
}
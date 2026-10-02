package com.verbot.auth.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.auth.dto.request.BindEmailRequest;
import com.verbot.auth.dto.request.ChangePasswordRequest;
import com.verbot.auth.dto.request.LoginRequest;
import com.verbot.auth.dto.request.RegisterRequest;
import com.verbot.auth.dto.request.ResetPasswordRequest;
import com.verbot.auth.dto.request.SendCodeRequest;
import com.verbot.auth.dto.response.CheckPhoneData;
import com.verbot.auth.dto.response.LoginData;
import com.verbot.auth.dto.response.RegisterData;
import com.verbot.auth.dto.response.TokenData;
import com.verbot.auth.entity.User;
import com.verbot.auth.enums.VerificationScene;
import com.verbot.auth.mapper.UserMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

/**
 * 认证服务实现（骨架）。
 *
 * <p>用途：实现 {@link AuthService}。已可运行的方法为 {@link #sendCode} 与 {@link #checkPhone}；
 * 其余方法为 P0 骨架，方法体标有 TODO(P1) 并抛出统一业务异常（50001 + TODO 文案），
 * 未返回任何伪造的 Token 或用户数据。</p>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §15 第 8 条 认证流程}、
 * {@code contracts/openapi/java-api.yaml} 第二节（tag: auth）。</p>
 *
 * <p>实现依赖提示（供 P1 接手）：</p>
 * <ul>
 *   <li>密码：注入 {@code BCryptPasswordEncoder}（见 CryptoConfig）；</li>
 *   <li>Token：使用 Sa-Token（{@code StpUtil.login(userId)} / {@code StpUtil.getTokenValue()} /
 *       {@code StpUtil.getTokenTimeout()}），有效期 7200 秒；</li>
 *   <li>验证码：调用 {@link VerificationCodeService#verifyCode}；</li>
 *   <li>多用户隔离：所有查询必须带 user_id 条件（doc/安全沙箱设计.md §六 多用户数据隔离）。</li>
 * </ul>
 */
@Service
public class AuthServiceImpl implements AuthService {

    private final VerificationCodeService verificationCodeService;

    private final UserMapper userMapper;

    public AuthServiceImpl(VerificationCodeService verificationCodeService, UserMapper userMapper) {
        this.verificationCodeService = verificationCodeService;
        this.userMapper = userMapper;
    }

    @Override
    public void sendCode(SendCodeRequest request, String sendIp) {
        VerificationScene scene = VerificationScene.fromValue(request.getType());
        verificationCodeService.sendCode(request.getTarget(), scene, request.getAreaCode(), sendIp);
    }

    @Override
    public CheckPhoneData checkPhone(String phone) {
        if (!StringUtils.hasText(phone)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "手机号不能为空");
        }
        User user = userMapper.selectOne(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getPhone, phone)
                        .eq(User::getIsDeleted, false)
                        .last("LIMIT 1"));
        return new CheckPhoneData(user != null);
    }

    @Override
    public RegisterData register(RegisterRequest request) {
        // TODO(P1): 支持手机号+区号拼接（area_code）与 username/phone/email 唯一性预检，
        //  TODO(P1): 校验 phone_code（scene=register），BCrypt 加密后写入 users，
        //  TODO(P1): 置 phone_verified_at 与可选 email/email_verified_at，随后签发 JWT。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 注册流程待实现（BCrypt 加密 + 验证码核销 + 唯一性校验 + JWT 签发）");
    }

    @Override
    public LoginData login(LoginRequest request) {
        // TODO(P1): 按 method 分派：password 校验密码、phone/email 核销验证码，
        //  TODO(P1): 校验账号状态（status=1、is_deleted=false），更新 last_login_at，签发 JWT。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 登录流程待实现（三种方式分派 + JWT 签发）");
    }

    @Override
    public TokenData refreshToken() {
        // TODO(P1): 基于当前登录态（StpUtil.getLoginId()）重新签发 Token，
        //  TODO(P1): expires_in 返回 Sa-Token 剩余有效期或配置值（7200 秒）。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 刷新 Token 待实现");
    }

    @Override
    public void changePassword(ChangePasswordRequest request) {
        // TODO(P1): 取当前登录用户 -> 校验旧密码 -> BCrypt 加密新密码 -> 更新 password_hash。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 修改密码待实现（需旧密码校验）");
    }

    @Override
    public void resetPassword(ResetPasswordRequest request) {
        // TODO(P1): 按 phone 查用户 -> 核销 phone_code（scene=reset_password）-> 更新 password_hash。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 手机验证码重置密码待实现");
    }

    @Override
    public void bindEmail(BindEmailRequest request) {
        // TODO(P1): 取当前登录用户 -> 核销 email_code（scene=bind_email）-> 邮箱唯一性校验
        //  TODO(P1): （已绑定他人返回 40903）-> 写入 email 与 email_verified_at。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 绑定邮箱待实现");
    }

    @Override
    public void deleteAccount() {
        // TODO(P1): 取当前登录用户 -> 置 is_deleted=1 与 deleted_at（软注销，保留 30 天），
        //  TODO(P1): 并使当前 Token 失效（StpUtil.logout()）。
        throw new BusinessException(ResultCode.INTERNAL_ERROR,
                "TODO(P1): 账号软注销待实现");
    }
}
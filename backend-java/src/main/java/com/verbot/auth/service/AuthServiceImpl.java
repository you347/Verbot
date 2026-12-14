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

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.time.LocalDate;
import java.time.LocalDateTime;

/**
 * 认证服务实现。
 *
 * <p>用途：实现 {@link AuthService} 的全部 9 个接口。已实现：{@link #sendCode}、{@link #checkPhone}、
 * {@link #register}、{@link #login}、{@link #refreshToken}、{@link #changePassword}、
 * {@link #resetPassword}、{@link #bindEmail}、{@link #deleteAccount}。</p>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §十五 第 8 条}、
 * {@code contracts/openapi/java-api.yaml} 第二节（tag: auth）。</p>
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>密码：{@code BCryptPasswordEncoder(cost=10)}（见 {@code CryptoConfig}）；</li>
 *   <li>Token：Sa-Token（{@code StpUtil.login(userId)} / {@code StpUtil.getTokenValue()} /
 *       {@code StpUtil.getTokenTimeout()}），有效期 7200 秒；</li>
 *   <li>验证码：调用 {@link VerificationCodeService#verifyCode} 一次性核销（成功即作废，失败累计）；</li>
 *   <li>多用户隔离：账号态接口（refresh/password/bind-email/account）一律从 Sa-Token 当前登录态
 *       取 userId，并以 {@code id = userId AND is_deleted = 0} 过滤
 *       （见 doc/安全沙箱设计.md §六 多用户数据隔离）。</li>
 * </ul>
 *
 * <p>安全说明：不返回伪造 Token；错误码仅复用冻结的 {@link ResultCode}，未新增码值。</p>
 */
@Service
public class AuthServiceImpl implements AuthService {

    /** Token 有效期（秒），与契约 java-api.yaml（expires_in = 7200）及 sa-token.timeout 一致。 */
    private static final int TOKEN_TIMEOUT_SECONDS = 7200;

    /** 手机号默认国际区号（注册请求体不含区号，按 schema 默认 +86）。 */
    private static final String DEFAULT_AREA_CODE = "+86";

    /** 登录方式：账号 + 密码。 */
    private static final String METHOD_PASSWORD = "password";

    /** 登录方式：手机号 + 验证码。 */
    private static final String METHOD_PHONE = "phone";

    /** 登录方式：邮箱 + 验证码。 */
    private static final String METHOD_EMAIL = "email";

    private final VerificationCodeService verificationCodeService;

    private final UserMapper userMapper;

    private final BCryptPasswordEncoder passwordEncoder;

    public AuthServiceImpl(VerificationCodeService verificationCodeService,
                           UserMapper userMapper,
                           BCryptPasswordEncoder passwordEncoder) {
        this.verificationCodeService = verificationCodeService;
        this.userMapper = userMapper;
        this.passwordEncoder = passwordEncoder;
    }

    @Override
    public String sendCode(SendCodeRequest request, String sendIp) {
        VerificationScene scene = VerificationScene.fromValue(request.getType());
        return verificationCodeService.sendCode(
                request.getTarget(), scene, request.getAreaCode(), sendIp);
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
    @Transactional
    public RegisterData register(RegisterRequest request) {
        String username = request.getUsername();
        String phone = request.getPhone();
        String email = request.getEmail();

        // 1. 唯一性预检（先于验证码核销，避免用户改名字/换号时白白浪费验证码）。
        //    唯一索引含软删记录，故此处不加 is_deleted 过滤。
        ensureUsernameAvailable(username);
        ensurePhoneAvailable(phone);
        if (StringUtils.hasText(email)) {
            ensureEmailAvailable(email);
        }

        // 2. 核销手机验证码（scene=register），一次性使用
        verificationCodeService.verifyCode(phone, VerificationScene.REGISTER, request.getPhoneCode());

        // 3. 落库：密码只存 BCrypt 哈希；注册以手机验证为准，邮箱此环节未经验证
        User user = new User();
        user.setUsername(username);
        user.setPasswordHash(passwordEncoder.encode(request.getPassword()));
        user.setPhone(phone);
        user.setPhoneCode(DEFAULT_AREA_CODE);
        user.setPhoneVerifiedAt(LocalDateTime.now());
        if (StringUtils.hasText(email)) {
            user.setEmail(email);
        }
        applyBirthday(user, request.getBirthday());
        user.setStatus(1);
        user.setIsDeleted(false);
        userMapper.insert(user);

        // 4. 签发 Token（Sa-Token，7200 秒）
        Long userId = user.getId();
        StpUtil.login(userId);
        return new RegisterData(userId, username, phone, StpUtil.getTokenValue(), resolveExpiresIn());
    }

    @Override
    @Transactional
    public LoginData login(LoginRequest request) {
        String method = request.getMethod();
        if (!StringUtils.hasText(method)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "登录方式(method)不能为空");
        }

        User user = switch (method) {
            case METHOD_PASSWORD -> loginByPassword(request);
            case METHOD_PHONE -> loginByPhone(request);
            case METHOD_EMAIL -> loginByEmail(request);
            default -> throw new BusinessException(ResultCode.PARAM_INVALID, "不支持的登录方式(method): " + method);
        };

        // 账号状态校验（禁用账号不可登录）
        if (user.getStatus() == null || user.getStatus() != 1) {
            throw new BusinessException(ResultCode.FORBIDDEN, "账号已被禁用");
        }

        // 更新最后登录时间（带 user_id 隔离条件）
        userMapper.update(null, Wrappers.<User>lambdaUpdate()
                .eq(User::getId, user.getId())
                .eq(User::getIsDeleted, false)
                .set(User::getLastLoginAt, LocalDateTime.now()));

        StpUtil.login(user.getId());
        String token = StpUtil.getTokenValue();
        boolean hasEmail = StringUtils.hasText(user.getEmail());
        return new LoginData(user.getId(), user.getUsername(), user.getPhone(),
                user.getEmail(), hasEmail, token, resolveExpiresIn());
    }

    @Override
    public TokenData refreshToken() {
        long userId = requireLoginUserId();
        // 重新签发以换取新 Token（旧 Token 在有效期内仍可继续使用）
        StpUtil.login(userId);
        return new TokenData(StpUtil.getTokenValue(), resolveExpiresIn());
    }

    @Override
    public void changePassword(ChangePasswordRequest request) {
        long userId = requireLoginUserId();
        User user = findActiveById(userId);
        if (user.getPasswordHash() == null
                || !passwordEncoder.matches(request.getOldPassword(), user.getPasswordHash())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "旧密码错误");
        }
        user.setPasswordHash(passwordEncoder.encode(request.getNewPassword()));
        userMapper.updateById(user);
        // 改密后吊销该账号全部已签发 Token，防止旧 Token 继续访问
        StpUtil.logout(userId);
    }

    @Override
    @Transactional
    public void resetPassword(ResetPasswordRequest request) {
        // 先核销验证码再查用户，避免未持有验证码时通过错误码探测手机号是否注册
        verificationCodeService.verifyCode(
                request.getPhone(), VerificationScene.RESET_PASSWORD, request.getPhoneCode());
        User user = findActiveByPhone(request.getPhone());
        if (user == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "用户不存在");
        }
        user.setPasswordHash(passwordEncoder.encode(request.getNewPassword()));
        userMapper.updateById(user);
        // 重置密码后吊销该账号全部已签发 Token（含当前设备与其他设备）
        StpUtil.logout(user.getId());
    }

    @Override
    @Transactional
    public void bindEmail(BindEmailRequest request) {
        long userId = requireLoginUserId();
        User user = findActiveById(userId);

        // 邮箱唯一性：不得被其他账号占用（唯一索引含软删记录，故不加 is_deleted 过滤）
        Long boundByOthers = userMapper.selectCount(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getEmail, request.getEmail())
                        .ne(User::getId, userId));
        if (boundByOthers != null && boundByOthers > 0) {
            throw new BusinessException(ResultCode.EMAIL_BOUND);
        }

        verificationCodeService.verifyCode(
                request.getEmail(), VerificationScene.BIND_EMAIL, request.getEmailCode());

        user.setEmail(request.getEmail());
        user.setEmailVerifiedAt(LocalDateTime.now());
        userMapper.updateById(user);
    }

    @Override
    public void deleteAccount() {
        long userId = requireLoginUserId();
        User user = findActiveById(userId);
        user.setIsDeleted(true);
        user.setDeletedAt(LocalDateTime.now());
        userMapper.updateById(user);
        // 注销后吊销该账号全部设备的 Token（而非仅当前请求 Token）
        StpUtil.logout(userId);
    }

    // ---------------------------------------------------------------------
    // 内部方法
    // ---------------------------------------------------------------------

    private User loginByPassword(LoginRequest request) {
        if (!StringUtils.hasText(request.getUsername()) || !StringUtils.hasText(request.getPassword())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "账号与密码不能为空");
        }
        User user = userMapper.selectOne(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getUsername, request.getUsername())
                        .eq(User::getIsDeleted, false)
                        .last("LIMIT 1"));
        if (user == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "用户不存在");
        }
        if (user.getPasswordHash() == null
                || !passwordEncoder.matches(request.getPassword(), user.getPasswordHash())) {
            throw new BusinessException(ResultCode.UNAUTHORIZED, "账号或密码错误");
        }
        return user;
    }

    private User loginByPhone(LoginRequest request) {
        if (!StringUtils.hasText(request.getPhone()) || !StringUtils.hasText(request.getPhoneCode())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "手机号与验证码不能为空");
        }
        User user = findActiveByPhone(request.getPhone());
        if (user == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "用户不存在");
        }
        verificationCodeService.verifyCode(
                request.getPhone(), VerificationScene.LOGIN, request.getPhoneCode());
        return user;
    }

    private User loginByEmail(LoginRequest request) {
        if (!StringUtils.hasText(request.getEmail()) || !StringUtils.hasText(request.getEmailCode())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "邮箱与验证码不能为空");
        }
        User user = userMapper.selectOne(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getEmail, request.getEmail())
                        .eq(User::getIsDeleted, false)
                        .last("LIMIT 1"));
        if (user == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "用户不存在");
        }
        verificationCodeService.verifyCode(
                request.getEmail(), VerificationScene.LOGIN, request.getEmailCode());
        return user;
    }

    /** 取当前登录用户 ID；未登录时转统一业务码 40101。 */
    /**
     * 生日可选；一旦填写，必须是真实日期、早于今天且年龄大于 8 岁。
     * 放在服务层而不是只靠 DTO 注解，保证任何调用路径都过同一口径。
     */
    private void applyBirthday(User user, LocalDate birthday) {
        if (birthday == null) {
            return;
        }
        LocalDate today = LocalDate.now();
        if (!birthday.isBefore(today)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "生日必须早于今天");
        }
        if (!birthday.plusYears(8).isBefore(today)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "年龄必须大于 8 岁");
        }
        if (birthday.isBefore(LocalDate.of(1900, 1, 1))) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "生日格式不正确");
        }
        user.setBirthday(birthday);
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    /** 按主键 + user_id 隔离条件取未注销用户。 */
    private User findActiveById(long userId) {
        User user = userMapper.selectOne(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getId, userId)
                        .eq(User::getIsDeleted, false)
                        .last("LIMIT 1"));
        if (user == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "用户不存在");
        }
        return user;
    }

    private User findActiveByPhone(String phone) {
        return userMapper.selectOne(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getPhone, phone)
                        .eq(User::getIsDeleted, false)
                        .last("LIMIT 1"));
    }

    private void ensureUsernameAvailable(String username) {
        if (userMapper.selectCount(Wrappers.<User>lambdaQuery().eq(User::getUsername, username)) > 0) {
            throw new BusinessException(ResultCode.ACCOUNT_EXISTS);
        }
    }

    private void ensurePhoneAvailable(String phone) {
        if (userMapper.selectCount(Wrappers.<User>lambdaQuery().eq(User::getPhone, phone)) > 0) {
            throw new BusinessException(ResultCode.PHONE_REGISTERED);
        }
    }

    private void ensureEmailAvailable(String email) {
        if (userMapper.selectCount(Wrappers.<User>lambdaQuery().eq(User::getEmail, email)) > 0) {
            throw new BusinessException(ResultCode.EMAIL_BOUND);
        }
    }

    /** Token 剩余有效期（秒）；无法取得或为"永不过期(-1)"时回落到契约值 7200。 */
    private int resolveExpiresIn() {
        try {
            long timeout = StpUtil.getTokenTimeout();
            if (timeout > 0 && timeout <= Integer.MAX_VALUE) {
                return (int) timeout;
            }
        } catch (RuntimeException ignored) {
            // 仅影响 expires_in 展示，不影响安全，回落到契约默认值
        }
        return TOKEN_TIMEOUT_SECONDS;
    }
}
package com.verbot.auth.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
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
import com.verbot.auth.dto.response.LoginSessionData;
import com.verbot.auth.dto.response.RegisterData;
import com.verbot.auth.dto.response.SessionListData;
import com.verbot.auth.dto.response.TokenData;
import com.verbot.auth.entity.User;
import com.verbot.auth.enums.VerificationScene;
import com.verbot.auth.mapper.UserMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.security.PasswordPolicy;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.jwt.SaJwtUtil;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;

/**
 * 认证服务实现。
 *
 * <p>用途：实现 {@link AuthService} 的全部 9 个接口。注册与找回密码支持手机号或邮箱二选一，
 * 手机号不强制绑定。已实现：{@link #sendCode}、{@link #checkPhone}、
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

    /** 账号不存在时用于占位比对的 BCrypt 哈希，降低时序差异导致的账号枚举风险。 */
    private static final String DUMMY_PASSWORD_HASH =
            new BCryptPasswordEncoder().encode("verbot-dummy-password-not-used");

    private final VerificationCodeService verificationCodeService;

    private final UserMapper userMapper;

    private final BCryptPasswordEncoder passwordEncoder;

    private final AuthSessionService authSessionService;

    private final AuthAbuseGuard authAbuseGuard;

    /** JWT 签名密钥（与 Sa-Token 配置一致），用于过期宽限期刷新时校验 Token 签名。 */
    private final String jwtSecretKey;

    private static final Logger log = LoggerFactory.getLogger(AuthServiceImpl.class);

    /** 便携包默认账号凭据文件（由启动器注入）；该账号首次成功登录/改密后删除。 */
    @Value("${verbot.auth.default-account-file:}")
    private String defaultAccountFile = "";

    /** 便携包默认账号用户名（由启动器注入）；与登录用户名一致时才触发凭据文件清理。 */
    @Value("${verbot.auth.default-account-user:}")
    private String defaultAccountUser = "";

    public AuthServiceImpl(VerificationCodeService verificationCodeService,
                           UserMapper userMapper,
                           BCryptPasswordEncoder passwordEncoder,
                           AuthSessionService authSessionService,
                           AuthAbuseGuard authAbuseGuard,
                           @Value("${sa-token.jwt-secret-key:}") String jwtSecretKey) {
        this.verificationCodeService = verificationCodeService;
        this.userMapper = userMapper;
        this.passwordEncoder = passwordEncoder;
        this.authSessionService = authSessionService;
        this.authAbuseGuard = authAbuseGuard;
        this.jwtSecretKey = jwtSecretKey;
    }

    @Override
    public String sendCode(SendCodeRequest request, String sendIp) {
        VerificationScene scene = VerificationScene.fromValue(request.getType());
        return verificationCodeService.sendCode(
                request.getTarget(), scene, request.getAreaCode(), sendIp);
    }

    @Override
    public CheckPhoneData checkPhone(String phone, String clientIp) {
        if (!StringUtils.hasText(phone)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "手机号不能为空");
        }
        // 按 IP 限流，提高批量探测手机号注册状态的攻击成本
        authAbuseGuard.consumePhoneCheck(clientIp);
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
        // P1（M-05）：长度/弱口令先于验证码核销校验，避免弱口令白白烧掉一次验证码
        ensurePasswordStrength(request.getPassword());
        String username = request.getUsername();
        String phone = normalizeTarget(request.getPhone());
        String email = normalizeTarget(request.getEmail());
        String phoneCode = normalizeTarget(request.getPhoneCode());
        String emailCode = normalizeTarget(request.getEmailCode());
        boolean usePhone = StringUtils.hasText(phone);
        boolean hasEmail = StringUtils.hasText(email);

        // 手机号与邮箱均不强制绑定，但至少要有一组可验证的联系方式
        if (!usePhone && !hasEmail) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请填写手机号或邮箱");
        }
        if (usePhone && !StringUtils.hasText(phoneCode)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请填写手机验证码");
        }
        if (!usePhone && !StringUtils.hasText(emailCode)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请填写邮箱验证码");
        }

        // 1. 先核销验证码（scene=register），再查唯一性：未持有验证码无法探测账号/手机号/邮箱是否已注册。
        //    验证码一次性使用：有手机号走手机通道，否则走邮箱通道。
        if (usePhone) {
            verificationCodeService.verifyCode(phone, VerificationScene.REGISTER, phoneCode);
        } else {
            verificationCodeService.verifyCode(email, VerificationScene.REGISTER, emailCode);
        }

        // 2. 唯一性预检（唯一索引含软删记录，故此处不加 is_deleted 过滤）
        ensureUsernameAvailable(username);
        if (usePhone) {
            ensurePhoneAvailable(phone);
        }
        if (hasEmail) {
            ensureEmailAvailable(email);
        }

        // 3. 落库：密码只存 BCrypt 哈希；仅记录并标记本次实际验证的联系方式
        LocalDateTime now = LocalDateTime.now();
        User user = new User();
        user.setUsername(username);
        user.setPasswordHash(passwordEncoder.encode(request.getPassword()));
        user.setPhone(phone);
        user.setPhoneCode(DEFAULT_AREA_CODE);
        if (usePhone) {
            user.setPhoneVerifiedAt(now);
        }
        if (hasEmail) {
            user.setEmail(email);
            if (!usePhone) {
                user.setEmailVerifiedAt(now);
            }
        }
        applyBirthday(user, request.getBirthday());
        user.setStatus(1);
        user.setIsDeleted(false);
        userMapper.insert(user);

        // 4. 签发 Token（Sa-Token，7200 秒）
        Long userId = user.getId();
        StpUtil.login(userId, AuthTokenClaims.loginParameter());
        String token = StpUtil.getTokenValue();
        authSessionService.recordToken(token, userId);
        return new RegisterData(userId, username, phone, token, resolveExpiresIn());
    }

    @Override
    @Transactional
    public LoginData login(LoginRequest request, String clientIp) {
        String method = request.getMethod();
        if (!StringUtils.hasText(method)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "登录方式(method)不能为空");
        }

        User user = switch (method) {
            case METHOD_PASSWORD -> loginByPassword(request, clientIp);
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

        StpUtil.login(user.getId(), AuthTokenClaims.loginParameter());
        String token = StpUtil.getTokenValue();
        authSessionService.recordToken(token, user.getId());
        clearDefaultAccountCredentialFile(user.getUsername());
        boolean hasEmail = StringUtils.hasText(user.getEmail());
        return new LoginData(user.getId(), user.getUsername(), user.getPhone(),
                user.getEmail(), hasEmail, token, resolveExpiresIn());
    }

    @Override
    public TokenData refreshToken() {
        String oldToken = StpUtil.getTokenValue();
        if (!StringUtils.hasText(oldToken)) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
        // 并发刷新互斥：同一旧 Token 只允许一个请求完成轮换，避免一次凭证换出多个新 Token
        if (!authSessionService.tryAcquireRefreshLock(oldToken)) {
            throw new BusinessException(ResultCode.TOO_MANY_REQUESTS, "Token 正在刷新，请稍后重试");
        }
        try {
            Long userId = resolveRefreshUserId(oldToken);
            if (userId == null) {
                throw new BusinessException(ResultCode.UNAUTHORIZED);
            }
            // 账号被注销/禁用后不再续签
            User user = userMapper.selectOne(
                    Wrappers.<User>lambdaQuery()
                            .eq(User::getId, userId)
                            .eq(User::getIsDeleted, false)
                            .last("LIMIT 1"));
            if (user == null || user.getStatus() == null || user.getStatus() != 1) {
                authSessionService.revokeAllForUser(userId);
                StpUtil.logout(userId);
                throw new BusinessException(ResultCode.UNAUTHORIZED);
            }
            // 轮换：旧 Token 的服务端会话与刷新凭证一并作废，防止重放
            authSessionService.consumeToken(oldToken, userId);
            try {
                StpUtil.logoutByTokenValue(oldToken);
            } catch (RuntimeException ignored) {
                // 旧 Token 已过期（服务端无记录）时忽略
            }
            StpUtil.login(userId, AuthTokenClaims.loginParameter());
            String newToken = StpUtil.getTokenValue();
            authSessionService.recordToken(newToken, userId);
            return new TokenData(newToken, resolveExpiresIn());
        } finally {
            authSessionService.releaseRefreshLock(oldToken);
        }
    }

    @Override
    public void logout() {
        String token = StpUtil.getTokenValue();
        if (!StringUtils.hasText(token)) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
        Long userId = requireLoginUserId();
        authSessionService.consumeToken(token, userId);
        try {
            StpUtil.logoutByTokenValue(token);
        } catch (RuntimeException ignored) {
            // Token 已失效时仍视为登出成功
        }
        // 若当前请求上下文仍绑定旧 Token，清理登录态避免继续被识别
        try {
            StpUtil.logout();
        } catch (RuntimeException ignored) {
            // 忽略：logoutByTokenValue 已完成吊销
        }
    }

    @Override
    public void changePassword(ChangePasswordRequest request) {
        long userId = requireLoginUserId();
        User user = findActiveById(userId);
        if (user.getPasswordHash() == null
                || !passwordEncoder.matches(request.getOldPassword(), user.getPasswordHash())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "旧密码错误");
        }
        // P1（M-05）：旧密码验证通过后再校验新密码强度
        ensurePasswordStrength(request.getNewPassword());
        user.setPasswordHash(passwordEncoder.encode(request.getNewPassword()));
        userMapper.updateById(user);
        // 改密后吊销该账号全部已签发 Token（含宽限期刷新凭证），防止旧 Token 继续访问
        authSessionService.revokeAllForUser(userId);
        StpUtil.logout(userId);
        clearDefaultAccountCredentialFile(user.getUsername());
    }

    @Override
    @Transactional
    public void resetPassword(ResetPasswordRequest request) {
        // P1（M-05）：先校验强度再核销验证码，弱口令不消耗验证码
        ensurePasswordStrength(request.getNewPassword());
        String phone = normalizeTarget(request.getPhone());
        String email = normalizeTarget(request.getEmail());
        String phoneCode = normalizeTarget(request.getPhoneCode());
        String emailCode = normalizeTarget(request.getEmailCode());
        boolean usePhone = StringUtils.hasText(phone);
        boolean hasEmail = StringUtils.hasText(email);
        if (!usePhone && !hasEmail) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请填写手机号或邮箱");
        }
        if (usePhone && !StringUtils.hasText(phoneCode)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请填写手机验证码");
        }
        if (!usePhone && !StringUtils.hasText(emailCode)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请填写邮箱验证码");
        }

        // 先核销验证码再查用户，避免未持有验证码时通过错误码探测手机号/邮箱是否注册
        User user;
        if (usePhone) {
            verificationCodeService.verifyCode(phone, VerificationScene.RESET_PASSWORD, phoneCode);
            user = findActiveByPhone(phone);
        } else {
            verificationCodeService.verifyCode(email, VerificationScene.RESET_PASSWORD, emailCode);
            user = findActiveByEmail(email);
        }
        if (user == null) {
            // 反枚举：验证码已核销通过但账号不存在时同样返回成功，不暴露手机号/邮箱是否注册
            return;
        }
        user.setPasswordHash(passwordEncoder.encode(request.getNewPassword()));
        userMapper.updateById(user);
        // 重置密码后吊销该账号全部已签发 Token（含当前设备与其他设备及刷新凭证）
        authSessionService.revokeAllForUser(user.getId());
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
    @Transactional
    public void bindPhone(BindPhoneRequest request) {
        long userId = requireLoginUserId();
        User user = findActiveById(userId);
        String phone = normalizeTarget(request.getPhone());
        String phoneCode = normalizeTarget(request.getPhoneCode());
        if (phone == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "手机号不能为空");
        }
        if (phoneCode == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请填写手机验证码");
        }
        if (phone.equals(user.getPhone())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "该手机号已绑定当前账号");
        }
        // 先核销新手机验证码再查唯一性，避免未持有验证码时探测手机号是否已被绑定
        verificationCodeService.verifyCode(phone, VerificationScene.BIND_PHONE, phoneCode);
        // 唯一性：不得被其他账号占用（唯一索引含软删记录，故不加 is_deleted 过滤）
        Long boundByOthers = userMapper.selectCount(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getPhone, phone)
                        .ne(User::getId, userId));
        if (boundByOthers != null && boundByOthers > 0) {
            throw new BusinessException(ResultCode.PHONE_REGISTERED);
        }
        String areaCode = normalizeTarget(request.getAreaCode());
        user.setPhone(phone);
        user.setPhoneCode(areaCode != null ? areaCode : DEFAULT_AREA_CODE);
        user.setPhoneVerifiedAt(LocalDateTime.now());
        userMapper.updateById(user);
    }

    @Override
    @Transactional
    public void unbindPhone(UnbindPhoneRequest request) {
        long userId = requireLoginUserId();
        User user = findActiveById(userId);
        String phone = normalizeTarget(user.getPhone());
        if (phone == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "当前账号未绑定手机号");
        }
        // 至少保留一种登录/找回凭证：未绑定邮箱时禁止解绑手机号
        if (!StringUtils.hasText(user.getEmail())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请先绑定邮箱后再解绑手机号");
        }
        String phoneCode = normalizeTarget(request.getPhoneCode());
        if (phoneCode == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请填写手机验证码");
        }
        verificationCodeService.verifyCode(phone, VerificationScene.UNBIND_PHONE, phoneCode);
        // MyBatis-Plus updateById 忽略 null 字段，清空绑定必须用 UpdateWrapper 显式 SET NULL
        userMapper.update(null, new LambdaUpdateWrapper<User>()
                .eq(User::getId, userId)
                .eq(User::getIsDeleted, false)
                .set(User::getPhone, null)
                .set(User::getPhoneCode, DEFAULT_AREA_CODE)
                .set(User::getPhoneVerifiedAt, null));
    }

    @Override
    @Transactional
    public void unbindEmail(UnbindEmailRequest request) {
        long userId = requireLoginUserId();
        User user = findActiveById(userId);
        String email = normalizeTarget(user.getEmail());
        if (email == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "当前账号未绑定邮箱");
        }
        // 至少保留一种登录/找回凭证：未绑定手机号时禁止解绑邮箱
        if (!StringUtils.hasText(user.getPhone())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请先绑定手机号后再解绑邮箱");
        }
        String emailCode = normalizeTarget(request.getEmailCode());
        if (emailCode == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请填写邮箱验证码");
        }
        verificationCodeService.verifyCode(email, VerificationScene.UNBIND_EMAIL, emailCode);
        userMapper.update(null, new LambdaUpdateWrapper<User>()
                .eq(User::getId, userId)
                .eq(User::getIsDeleted, false)
                .set(User::getEmail, null)
                .set(User::getEmailVerifiedAt, null));
    }

    @Override
    public SessionListData listSessions() {
        long userId = requireLoginUserId();
        String currentToken = StpUtil.getTokenValue();
        List<LoginSessionData> sessions = authSessionService.listSessions(userId, currentToken);
        return new SessionListData(sessions);
    }

    @Override
    public void revokeSession(String sessionId) {
        long userId = requireLoginUserId();
        String target = normalizeTarget(sessionId);
        if (target == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "会话 ID 不能为空");
        }
        boolean existed = authSessionService.revokeSession(userId, target);
        // 同步吊销 Sa-Token 侧对应 Token（Simple 模式下会话与 Token 列表绑定）
        try {
            for (String token : StpUtil.getTokenValueListByLoginId(userId)) {
                if (authSessionService.sessionIdOf(token).equals(target)) {
                    StpUtil.logoutByTokenValue(token);
                }
            }
        } catch (RuntimeException ignored) {
            // Sa-Token 会话已失效时忽略
        }
        if (!existed) {
            throw new BusinessException(ResultCode.NOT_FOUND, "会话不存在");
        }
    }

    @Override
    public void revokeAllSessions() {
        long userId = requireLoginUserId();
        authSessionService.revokeAllForUser(userId);
        StpUtil.logout(userId);
    }

    @Override
    public void deleteAccount() {
        long userId = requireLoginUserId();
        User user = findActiveById(userId);
        user.setIsDeleted(true);
        user.setDeletedAt(LocalDateTime.now());
        userMapper.updateById(user);
        // 注销后吊销该账号全部设备的 Token（而非仅当前请求 Token）及刷新凭证
        authSessionService.revokeAllForUser(userId);
        StpUtil.logout(userId);
    }

    // ---------------------------------------------------------------------
    // 内部方法
    // ---------------------------------------------------------------------

    private User loginByPassword(LoginRequest request, String clientIp) {
        if (!StringUtils.hasText(request.getUsername()) || !StringUtils.hasText(request.getPassword())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "账号与密码不能为空");
        }
        String username = request.getUsername();
        // 失败次数锁定 / IP 限流前置校验
        authAbuseGuard.checkPasswordLoginAllowed(username, clientIp);
        User user = userMapper.selectOne(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getUsername, username)
                        .eq(User::getIsDeleted, false)
                        .last("LIMIT 1"));
        boolean hasHash = user != null && user.getPasswordHash() != null;
        // 未知账号同样执行一次 BCrypt 比对，避免通过响应耗时差异枚举账号
        String hashToCheck = hasHash ? user.getPasswordHash() : DUMMY_PASSWORD_HASH;
        boolean matched = passwordEncoder.matches(request.getPassword(), hashToCheck) && hasHash;
        if (!matched) {
            authAbuseGuard.recordPasswordLoginFailure(username, clientIp);
            // 与验证码登录保持统一错误码与文案，避免暴露账号是否存在
            throw new BusinessException(ResultCode.UNAUTHORIZED, "账号或密码错误");
        }
        authAbuseGuard.clearPasswordLoginFailures(username);
        return user;
    }

    private User loginByPhone(LoginRequest request) {
        if (!StringUtils.hasText(request.getPhone()) || !StringUtils.hasText(request.getPhoneCode())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "手机号与验证码不能为空");
        }
        // 先核销验证码再查用户，避免未持有验证码时通过错误码差异探测手机号是否注册
        verificationCodeService.verifyCode(
                request.getPhone(), VerificationScene.LOGIN, request.getPhoneCode());
        User user = findActiveByPhone(request.getPhone());
        if (user == null) {
            throw new BusinessException(ResultCode.UNAUTHORIZED, "账号或验证码错误");
        }
        return user;
    }

    private User loginByEmail(LoginRequest request) {
        if (!StringUtils.hasText(request.getEmail()) || !StringUtils.hasText(request.getEmailCode())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "邮箱与验证码不能为空");
        }
        // 先核销验证码再查用户，避免未持有验证码时通过错误码差异探测邮箱是否注册
        verificationCodeService.verifyCode(
                request.getEmail(), VerificationScene.LOGIN, request.getEmailCode());
        User user = userMapper.selectOne(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getEmail, request.getEmail())
                        .eq(User::getIsDeleted, false)
                        .last("LIMIT 1"));
        if (user == null) {
            throw new BusinessException(ResultCode.UNAUTHORIZED, "账号或验证码错误");
        }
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

    /**
     * 便携包默认账号凭据文件清理：该账号首次成功登录或修改密码后删除
     * {@code launcher\default-account.txt}，避免明文口令长期留在安装目录。
     *
     * <p>路径与用户名只来自启动器注入的部署配置；只允许删除固定文件名，其他路径一律忽略。</p>
     */
    void clearDefaultAccountCredentialFile(String username) {
        if (!StringUtils.hasText(defaultAccountFile) || !StringUtils.hasText(defaultAccountUser)
                || !StringUtils.hasText(username) || !defaultAccountUser.trim().equals(username.trim())) {
            return;
        }
        try {
            Path path = Path.of(defaultAccountFile.trim());
            Path fileName = path.getFileName();
            if (fileName == null || !"default-account.txt".equalsIgnoreCase(fileName.toString())) {
                return;
            }
            if (Files.deleteIfExists(path)) {
                log.info("默认账号首次登录/改密：已删除凭据文件 default-account.txt");
            }
        } catch (RuntimeException | IOException e) {
            log.warn("删除默认账号凭据文件失败：{}", e.getClass().getSimpleName());
        }
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    /**
     * P1（M-05）：注册 / 改密 / 找回密码共用的密码强度校验。
     * 判据集中在 {@link PasswordPolicy}，三个入口必须保持一致，改规则只改一处。
     */
    private static void ensurePasswordStrength(String password) {
        String reason = PasswordPolicy.check(password);
        if (reason != null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, reason);
        }
    }

    /**
     * 解析刷新请求对应的用户 ID。
     *
     * <p>优先走有效登录态；若 Token 已超过 2 小时服务端会话过期，
     * 则校验 JWT 签名并核对 Redis 中的一次性刷新凭证（宽限期内允许换取新 Token）。
     * 改密/重置/注销会清除刷新凭证，因此被吊销的会话无法借宽限期续命。</p>
     */
    private Long resolveRefreshUserId(String token) {
        try {
            Long fromDao = parseLoginId(StpUtil.getLoginIdByToken(token));
            if (fromDao != null) {
                return fromDao;
            }
        } catch (RuntimeException ignored) {
            // Token 非法或已过期，继续尝试宽限期校验
        }
        if (!StringUtils.hasText(jwtSecretKey)) {
            return null;
        }
        try {
            // Simple 模式签发的 JWT 不带 eff，需跳过过期声明校验，仅保留签名与 loginType 校验
            Object loginId = SaJwtUtil.getPayloadsNotCheck(token, StpUtil.getLoginType(), jwtSecretKey)
                    .get("loginId");
            Long parsed = parseLoginId(loginId);
            if (parsed != null && authSessionService.isRefreshable(token, parsed)) {
                return parsed;
            }
        } catch (RuntimeException ignored) {
            // 签名错误/格式非法，按未登录处理
        }
        return null;
    }

    private static Long parseLoginId(Object loginId) {
        if (loginId == null) {
            return null;
        }
        if (loginId instanceof Number number) {
            return number.longValue();
        }
        try {
            return Long.parseLong(String.valueOf(loginId));
        } catch (NumberFormatException e) {
            return null;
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

    private User findActiveByEmail(String email) {
        return userMapper.selectOne(
                Wrappers.<User>lambdaQuery()
                        .eq(User::getEmail, email)
                        .eq(User::getIsDeleted, false)
                        .last("LIMIT 1"));
    }

    /** 空白字符串按未填写处理，避免手机号/邮箱可选字段把空串带入校验与查询。 */
    private static String normalizeTarget(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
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
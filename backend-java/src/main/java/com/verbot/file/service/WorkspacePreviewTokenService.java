package com.verbot.file.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.file.dto.response.WorkspaceFileTicketData;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.Base64;

/**
 * 工作区预览票据（HMAC-SHA256，无状态）。
 *
 * <p>用途：iframe 渲染工作区 HTML 时无法携带 Authorization 头，因此由已登录的前端
 * 先换取一个短时票据，再把 {@code /api/v1/public-workspace/{token}/...} 交给 iframe。
 * 票据只包含 {@code userId/taskId/expires}，签名密钥取配置（优先 preview-secret，
 * 缺省回退 JWT 密钥；两者均未配置时 fail-closed，拒绝签发与校验，不使用硬编码默认密钥）。</p>
 *
 * <p>安全：常量时间比较；过期/伪造/任务归属不符一律 403，不返回内部信息。</p>
 */
@Component
public class WorkspacePreviewTokenService {

    /** 签名密钥字节；为 null 表示未配置密钥，所有签发/校验均拒绝（fail-closed）。 */
    private final byte[] key;

    /** 票据有效期（秒）：默认 30 分钟；前端在到期前自动换票，缩短泄露窗口。 */
    private final long ttlSeconds;

    public WorkspacePreviewTokenService(
            @Value("${verbot.workspace.preview-secret:}") String previewSecret,
            @Value("${sa-token.jwt-secret-key:}") String jwtSecret,
            @Value("${verbot.workspace.preview-ttl-seconds:1800}") long ttlSeconds) {
        String secret = previewSecret == null ? "" : previewSecret.trim();
        if (secret.isEmpty()) {
            secret = jwtSecret == null ? "" : jwtSecret.trim();
        }
        this.key = secret.isEmpty() ? null : secret.getBytes(StandardCharsets.UTF_8);
        this.ttlSeconds = Math.max(60, Math.min(ttlSeconds, 7 * 24 * 3600L));
    }

    /** 为任务签发票据；base_url 由前端拼同源路径直接交给 iframe。 */
    public WorkspaceFileTicketData issue(long userId, long taskId) {
        if (key == null) {
            // 未配置签名密钥时拒绝签发，避免使用可预测密钥伪造票据
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "工作区预览签名密钥未配置");
        }
        long expires = Instant.now().getEpochSecond() + ttlSeconds;
        String payload = userId + ":" + taskId + ":" + expires;
        String token = b64(payload.getBytes(StandardCharsets.UTF_8)) + "." + b64(sign(payload));
        String expiresAt = LocalDateTime.ofInstant(
                Instant.ofEpochSecond(expires), ZoneId.systemDefault()).toString();
        return new WorkspaceFileTicketData(token, "/api/v1/public-workspace/" + token, expiresAt);
    }

    /**
     * 校验票据并返回 {@code [userId, taskId]}。
     *
     * @throws BusinessException 403（伪造/过期/格式错误）
     */
    public long[] verify(String token) {
        if (key == null || token == null || token.isBlank()) {
            throw new BusinessException(ResultCode.FORBIDDEN, "预览票据无效");
        }
        int dot = token.indexOf('.');
        if (dot <= 0 || dot >= token.length() - 1) {
            throw new BusinessException(ResultCode.FORBIDDEN, "预览票据无效");
        }
        String payload;
        byte[] signature;
        try {
            payload = new String(Base64.getUrlDecoder().decode(token.substring(0, dot)),
                    StandardCharsets.UTF_8);
            signature = Base64.getUrlDecoder().decode(token.substring(dot + 1));
        } catch (IllegalArgumentException e) {
            throw new BusinessException(ResultCode.FORBIDDEN, "预览票据无效");
        }
        if (!MessageDigest.isEqual(sign(payload), signature)) {
            throw new BusinessException(ResultCode.FORBIDDEN, "预览票据无效");
        }
        String[] parts = payload.split(":");
        if (parts.length != 3) {
            throw new BusinessException(ResultCode.FORBIDDEN, "预览票据无效");
        }
        try {
            long userId = Long.parseLong(parts[0]);
            long taskId = Long.parseLong(parts[1]);
            long expires = Long.parseLong(parts[2]);
            if (Instant.now().getEpochSecond() > expires) {
                throw new BusinessException(ResultCode.FORBIDDEN, "预览票据已过期，请刷新页面");
            }
            return new long[]{userId, taskId};
        } catch (NumberFormatException e) {
            throw new BusinessException(ResultCode.FORBIDDEN, "预览票据无效");
        }
    }

    private byte[] sign(String payload) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key, "HmacSHA256"));
            return mac.doFinal(payload.getBytes(StandardCharsets.UTF_8));
        } catch (Exception e) {
            throw new IllegalStateException("预览票据签名失败", e);
        }
    }

    private static String b64(byte[] bytes) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }
}

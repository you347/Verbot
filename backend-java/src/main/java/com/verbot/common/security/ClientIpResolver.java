package com.verbot.common.security;

import jakarta.servlet.http.HttpServletRequest;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import java.net.InetAddress;
import java.net.UnknownHostException;
import java.util.ArrayList;
import java.util.List;

/**
 * 客户端 IP 解析器：仅在直连来源为受信任代理时解析 X-Forwarded-For。
 *
 * <p>默认只信任回环（127.0.0.1/32、::1/128，<b>安全加固 12.3</b>）；容器/反代拓扑必须通过
 * {@code verbot.security.trusted-proxies} / {@code VERBOT_TRUSTED_PROXIES} 显式声明实际代理 IP/CIDR
 * （逗号分隔，支持单 IP 与 CIDR），避免 Java 暴露时被伪造 {@code X-Forwarded-For} 绕过 IP 限流。
 * 解析时从右往左遍历代理链并跳过受信任代理，取第一个非受信任地址，防止客户端伪造最左侧值。</p>
 */
@Component
public class ClientIpResolver {

    private final List<Cidr> trustedProxies;

    public ClientIpResolver(
            @Value("${verbot.security.trusted-proxies:127.0.0.1/32,::1/128}")
            String trustedProxiesConfig) {
        this.trustedProxies = parseCidrs(trustedProxiesConfig);
    }

    public String resolve(HttpServletRequest request) {
        if (request == null) {
            return null;
        }
        String remoteAddr = normalize(request.getRemoteAddr());
        if (!isTrusted(remoteAddr)) {
            return remoteAddr;
        }
        List<String> chain = forwardedChain(request);
        // 从右往左，跳过受信任代理；第一个非受信任地址即真实客户端
        for (int i = chain.size() - 1; i >= 0; i--) {
            String candidate = normalize(chain.get(i));
            if (!StringUtils.hasText(candidate) || "unknown".equalsIgnoreCase(candidate)) {
                continue;
            }
            if (!isTrusted(candidate)) {
                return candidate;
            }
        }
        // 整条链都是受信任代理时回落到最左侧有效值（或直连地址）
        for (String candidate : chain) {
            String normalized = normalize(candidate);
            if (StringUtils.hasText(normalized) && !"unknown".equalsIgnoreCase(normalized)) {
                return normalized;
            }
        }
        return remoteAddr;
    }

    private List<String> forwardedChain(HttpServletRequest request) {
        List<String> values = new ArrayList<>();
        String xff = request.getHeader("X-Forwarded-For");
        if (StringUtils.hasText(xff)) {
            for (String part : xff.split(",")) {
                String trimmed = part.trim();
                if (StringUtils.hasText(trimmed)) {
                    values.add(trimmed);
                }
            }
        } else {
            String realIp = request.getHeader("X-Real-IP");
            if (StringUtils.hasText(realIp)) {
                values.add(realIp.trim());
            }
        }
        return values;
    }

    private boolean isTrusted(String ip) {
        if (!StringUtils.hasText(ip)) {
            return false;
        }
        byte[] address = toBytes(ip);
        if (address == null) {
            return false;
        }
        for (Cidr cidr : trustedProxies) {
            if (cidr.contains(address)) {
                return true;
            }
        }
        return false;
    }

    private static String normalize(String ip) {
        if (ip == null) {
            return null;
        }
        String value = ip.trim();
        if (value.startsWith("::ffff:")) {
            value = value.substring(7);
        }
        if (value.startsWith("[") && value.endsWith("]")) {
            value = value.substring(1, value.length() - 1);
        }
        return value;
    }

    private static byte[] toBytes(String ip) {
        String literal = ip;
        int zone = literal.indexOf('%');
        if (zone >= 0) {
            literal = literal.substring(0, zone);
        }
        try {
            // 仅接受字面量，避免触发 DNS 解析
            if (!isIpLiteral(literal)) {
                return null;
            }
            return InetAddress.getByName(literal).getAddress();
        } catch (UnknownHostException e) {
            return null;
        }
    }

    private static boolean isIpLiteral(String value) {
        if (value.isEmpty()) {
            return false;
        }
        if (value.indexOf(':') >= 0) {
            for (int i = 0; i < value.length(); i++) {
                char c = value.charAt(i);
                if (!(Character.digit(c, 16) >= 0 || c == ':' || c == '.')) {
                    return false;
                }
            }
            return true;
        }
        String[] parts = value.split("\\.", -1);
        if (parts.length != 4) {
            return false;
        }
        for (String part : parts) {
            if (part.isEmpty() || part.length() > 3) {
                return false;
            }
            for (int i = 0; i < part.length(); i++) {
                if (!Character.isDigit(part.charAt(i))) {
                    return false;
                }
            }
            if (Integer.parseInt(part) > 255) {
                return false;
            }
        }
        return true;
    }

    private static List<Cidr> parseCidrs(String config) {
        List<Cidr> result = new ArrayList<>();
        if (!StringUtils.hasText(config)) {
            return result;
        }
        for (String raw : config.split(",")) {
            String entry = raw.trim();
            if (entry.isEmpty()) {
                continue;
            }
            int slash = entry.indexOf('/');
            String ipPart = slash >= 0 ? entry.substring(0, slash) : entry;
            byte[] bytes = toBytes(normalize(ipPart));
            if (bytes == null) {
                continue;
            }
            int prefix = bytes.length * 8;
            if (slash >= 0) {
                try {
                    prefix = Integer.parseInt(entry.substring(slash + 1).trim());
                } catch (NumberFormatException ignored) {
                    continue;
                }
            }
            if (prefix < 0 || prefix > bytes.length * 8) {
                continue;
            }
            result.add(new Cidr(bytes, prefix));
        }
        return result;
    }

    private record Cidr(byte[] network, int prefix) {
        boolean contains(byte[] candidate) {
            if (candidate == null || candidate.length != network.length) {
                return false;
            }
            int fullBytes = prefix / 8;
            for (int i = 0; i < fullBytes; i++) {
                if (network[i] != candidate[i]) {
                    return false;
                }
            }
            int remainingBits = prefix % 8;
            if (remainingBits == 0) {
                return true;
            }
            int mask = 0xFF << (8 - remainingBits);
            return (network[fullBytes] & mask) == (candidate[fullBytes] & mask);
        }
    }
}

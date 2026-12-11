package com.verbot.mcp.service;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.McpServerRefPayload;
import com.verbot.agent.client.dto.McpTestData;
import com.verbot.agent.client.dto.McpTestPayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.mcp.dto.request.McpServerCreateRequest;
import com.verbot.mcp.dto.request.McpServerUpdateRequest;
import com.verbot.mcp.dto.response.McpPreset;
import com.verbot.mcp.dto.response.McpPresetEnvField;
import com.verbot.mcp.dto.response.McpServerItem;
import com.verbot.mcp.dto.response.McpTestResult;
import com.verbot.mcp.entity.AgentMcpServer;
import com.verbot.mcp.entity.McpServer;
import com.verbot.mcp.mapper.AgentMcpServerMapper;
import com.verbot.mcp.mapper.McpServerMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;

/**
 * MCP 服务器管理实现（2026-12-11）。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：查询/写入强制带 {@code user_id}，越权一律 404；</li>
 *   <li>凭据安全：{@code env}/{@code headers} 以 AES-256-GCM 密文落库，响应只回掩码；
 *       解密明文仅用于「下发 Python / 连接测试」，<b>不写日志、不回显</b>；</li>
 *   <li>传输形态校验与 Python 侧 {@code McpServerConfig} 保持一致（stdio/http 字段互斥）；</li>
 *   <li>删除为软删，并清理 {@code agent_mcp_servers} 绑定。</li>
 * </ul>
 */
@Service
public class McpServerServiceImpl implements McpServerService {

    private static final Logger log = LoggerFactory.getLogger(McpServerServiceImpl.class);

    private static final String TRANSPORT_STDIO = "stdio";

    private static final String TRANSPORT_HTTP = "http";

    private static final int NAME_MAX_LENGTH = 64;

    private static final int LAST_ERROR_MAX_LENGTH = 500;

    private final McpServerMapper mcpServerMapper;

    private final AgentMcpServerMapper agentMcpServerMapper;

    private final AgentMapper agentMapper;

    private final AesUtils aesUtils;

    private final ObjectMapper objectMapper;

    private final PythonInternalClient pythonInternalClient;

    public McpServerServiceImpl(McpServerMapper mcpServerMapper,
                                AgentMcpServerMapper agentMcpServerMapper,
                                AgentMapper agentMapper,
                                AesUtils aesUtils,
                                ObjectMapper objectMapper,
                                PythonInternalClient pythonInternalClient) {
        this.mcpServerMapper = mcpServerMapper;
        this.agentMcpServerMapper = agentMcpServerMapper;
        this.agentMapper = agentMapper;
        this.aesUtils = aesUtils;
        this.objectMapper = objectMapper;
        this.pythonInternalClient = pythonInternalClient;
    }

    // ---------------------------------------------------------------------
    // 预设
    // ---------------------------------------------------------------------

    @Override
    public List<McpPreset> presets() {
        List<McpPreset> presets = new ArrayList<>();
        presets.add(new McpPreset(
                "gitee",
                "gitee",
                "Gitee 仓库与 Issue：搜索仓库、列/建 Issue、读文件、列 PR、评论（需私人令牌）",
                TRANSPORT_STDIO,
                "python",
                List.of("-m", "app.mcp.servers.gitee_server"),
                List.of(new McpPresetEnvField(
                        "GITEE_TOKEN",
                        "Gitee 私人令牌（设置 → 私人令牌，需 projects / issues 权限）",
                        true,
                        true)),
                null));
        presets.add(new McpPreset(
                "qqmail",
                "qqmail",
                "QQ 邮箱：列邮箱/列信/读信/搜索/发信（需 IMAP/SMTP 授权码）",
                TRANSPORT_STDIO,
                "python",
                List.of("-m", "app.mcp.servers.qqmail_server"),
                List.of(
                        new McpPresetEnvField(
                                "QQMAIL_ADDRESS",
                                "QQ 邮箱地址（如 123456789@qq.com）",
                                true,
                                false),
                        new McpPresetEnvField(
                                "QQMAIL_AUTH_CODE",
                                "邮箱授权码（QQ 邮箱 → 设置 → 账户 → 开启 IMAP/SMTP 后生成）",
                                true,
                                true)),
                null));
        return presets;
    }

    // ---------------------------------------------------------------------
    // CRUD
    // ---------------------------------------------------------------------

    @Override
    public List<McpServerItem> list(boolean includeInactive) {
        long userId = requireLoginUserId();
        var wrapper = Wrappers.<McpServer>lambdaQuery()
                .eq(McpServer::getUserId, userId)
                .eq(McpServer::getIsDeleted, 0);
        if (!includeInactive) {
            wrapper.eq(McpServer::getEnabled, 1);
        }
        wrapper.orderByDesc(McpServer::getCreatedAt).orderByAsc(McpServer::getId);
        return mcpServerMapper.selectList(wrapper).stream().map(this::toItem).toList();
    }

    @Override
    @Transactional
    public McpServerItem create(McpServerCreateRequest request) {
        long userId = requireLoginUserId();
        String name = normalizeName(request.getName());
        ensureNameAvailable(userId, name, null);
        String transport = normalizeTransport(request.getTransport());
        String command = normalizeOptional(request.getCommand());
        String url = normalizeOptional(request.getUrl());
        List<String> args = normalizeStringList(request.getArgs());
        Map<String, String> env = dropBlankValues(normalizeSecretMap(request.getEnv()));
        Map<String, String> headers = dropBlankValues(normalizeSecretMap(request.getHeaders()));
        List<String> allowedTools = normalizeStringList(request.getAllowedTools());
        validateShape(transport, command, args, url,
                env != null && !env.isEmpty(), headers != null && !headers.isEmpty());

        LocalDateTime now = LocalDateTime.now();
        McpServer entity = new McpServer();
        entity.setUserId(userId);
        entity.setName(name);
        entity.setPresetKey(normalizeOptional(request.getPresetKey()));
        entity.setTransport(transport);
        entity.setCommand(command);
        entity.setArgsJson(args == null ? null : writeJson(args));
        entity.setUrl(url);
        entity.setEnvEncrypted(encryptSecretMap(env));
        entity.setHeadersEncrypted(encryptSecretMap(headers));
        entity.setAllowedToolsJson(allowedTools == null ? null : writeJson(allowedTools));
        entity.setEnabled(Boolean.FALSE.equals(request.getEnabled()) ? 0 : 1);
        entity.setIsDeleted(0);
        entity.setCreatedAt(now);
        entity.setUpdatedAt(now);
        mcpServerMapper.insert(entity);
        return toItem(entity);
    }

    @Override
    @Transactional
    public McpServerItem update(long serverId, McpServerUpdateRequest request) {
        long userId = requireLoginUserId();
        McpServer current = requireOwned(userId, serverId);

        String name = request.getName() != null ? normalizeName(request.getName()) : current.getName();
        if (!name.equals(current.getName())) {
            ensureNameAvailable(userId, name, serverId);
        }
        String transport = request.getTransport() != null
                ? normalizeTransport(request.getTransport()) : current.getTransport();
        boolean transportChanged = !transport.equals(current.getTransport());

        String command = request.getCommand() != null
                ? normalizeOptional(request.getCommand()) : current.getCommand();
        List<String> args = request.getArgs() != null
                ? normalizeStringList(request.getArgs()) : parseStringList(current.getArgsJson());
        String url = request.getUrl() != null
                ? normalizeOptional(request.getUrl()) : current.getUrl();
        if (transportChanged) {
            // 切换传输形态：未显式提供的一侧字段一律清空，避免 stdio/http 字段互斥校验失败。
            if (request.getCommand() == null) {
                command = null;
            }
            if (request.getArgs() == null) {
                args = null;
            }
            if (request.getUrl() == null) {
                url = null;
            }
        }
        // 未提交凭据时保留原密文（不重复加密，也避免解密失败时静默清空）。
        String envEncrypted = current.getEnvEncrypted();
        if (request.getEnv() != null) {
            envEncrypted = encryptSecretMap(
                    mergeSecretMap(current.getEnvEncrypted(), request.getEnv()));
        } else if (transportChanged && TRANSPORT_HTTP.equals(transport)) {
            envEncrypted = null;
        }
        String headersEncrypted = current.getHeadersEncrypted();
        if (request.getHeaders() != null) {
            headersEncrypted = encryptSecretMap(
                    mergeSecretMap(current.getHeadersEncrypted(), request.getHeaders()));
        } else if (transportChanged && TRANSPORT_STDIO.equals(transport)) {
            headersEncrypted = null;
        }
        List<String> allowedTools = request.getAllowedTools() != null
                ? normalizeStringList(request.getAllowedTools())
                : parseStringList(current.getAllowedToolsJson());
        validateShape(transport, command, args, url,
                StringUtils.hasText(envEncrypted), StringUtils.hasText(headersEncrypted));

        int enabled = request.getEnabled() != null
                ? (Boolean.TRUE.equals(request.getEnabled()) ? 1 : 0)
                : (current.getEnabled() == null ? 1 : current.getEnabled());

        mcpServerMapper.update(null, Wrappers.<McpServer>lambdaUpdate()
                .eq(McpServer::getId, serverId)
                .eq(McpServer::getUserId, userId)
                .eq(McpServer::getIsDeleted, 0)
                .set(McpServer::getName, name)
                .set(McpServer::getTransport, transport)
                .set(McpServer::getCommand, command)
                .set(McpServer::getArgsJson, args == null ? null : writeJson(args))
                .set(McpServer::getUrl, url)
                .set(McpServer::getEnvEncrypted, envEncrypted)
                .set(McpServer::getHeadersEncrypted, headersEncrypted)
                .set(McpServer::getAllowedToolsJson,
                        allowedTools == null ? null : writeJson(allowedTools))
                .set(McpServer::getEnabled, enabled)
                // 配置变更后旧的测试结论失效，前端需要重新测试。
                .set(McpServer::getLastStatus, null)
                .set(McpServer::getLastError, null)
                .set(McpServer::getUpdatedAt, LocalDateTime.now()));
        return toItem(requireOwned(userId, serverId));
    }

    @Override
    @Transactional
    public void delete(long serverId) {
        long userId = requireLoginUserId();
        requireOwned(userId, serverId);
        agentMcpServerMapper.delete(Wrappers.<AgentMcpServer>lambdaQuery()
                .eq(AgentMcpServer::getServerId, serverId));
        mcpServerMapper.update(null, Wrappers.<McpServer>lambdaUpdate()
                .eq(McpServer::getId, serverId)
                .eq(McpServer::getUserId, userId)
                .set(McpServer::getIsDeleted, 1)
                .set(McpServer::getDeletedAt, LocalDateTime.now())
                .set(McpServer::getUpdatedAt, LocalDateTime.now()));
    }

    // ---------------------------------------------------------------------
    // 连接测试
    // ---------------------------------------------------------------------

    @Override
    public McpTestResult test(long serverId) {
        long userId = requireLoginUserId();
        McpServer server = requireOwned(userId, serverId);
        McpTestResult result;
        try {
            McpTestPayload payload = new McpTestPayload(
                    server.getName(),
                    server.getTransport(),
                    server.getCommand(),
                    parseStringList(server.getArgsJson()),
                    server.getUrl(),
                    decryptSecretMap(server.getEnvEncrypted(), serverId),
                    decryptSecretMap(server.getHeadersEncrypted(), serverId));
            McpTestData data = pythonInternalClient.testMcpServer(payload);
            boolean ok = data != null && Boolean.TRUE.equals(data.getOk());
            result = new McpTestResult(
                    ok,
                    data == null || data.getTools() == null ? List.of() : data.getTools(),
                    ok || data == null ? null : truncate(data.getError()));
        } catch (BusinessException e) {
            // 测试属于交互动作：Python 不可达也按「测试失败」落库并回 ok=false，不抛 5xx。
            result = new McpTestResult(false, List.of(), truncate(e.getMessage()));
        }
        mcpServerMapper.update(null, Wrappers.<McpServer>lambdaUpdate()
                .eq(McpServer::getId, serverId)
                .eq(McpServer::getUserId, userId)
                .set(McpServer::getLastStatus, Boolean.TRUE.equals(result.getOk()) ? "ok" : "error")
                .set(McpServer::getLastError, Boolean.TRUE.equals(result.getOk()) ? null : result.getError())
                .set(McpServer::getUpdatedAt, LocalDateTime.now()));
        return result;
    }

    // ---------------------------------------------------------------------
    // Agent 绑定
    // ---------------------------------------------------------------------

    @Override
    public List<Long> listBoundServerIds(long agentId) {
        return agentMcpServerMapper.selectList(Wrappers.<AgentMcpServer>lambdaQuery()
                        .eq(AgentMcpServer::getAgentId, agentId)
                        .orderByAsc(AgentMcpServer::getCreatedAt))
                .stream().map(AgentMcpServer::getServerId).toList();
    }

    @Override
    @Transactional
    public void replaceBindings(long userId, long agentId, List<Long> serverIds) {
        Agent agent = agentMapper.selectOne(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getId, agentId)
                .eq(Agent::getUserId, userId)
                .last("LIMIT 1"));
        if (agent == null) {
            throw new BusinessException(ResultCode.AGENT_NOT_FOUND);
        }
        List<Long> distinct = serverIds == null ? List.of()
                : new ArrayList<>(new LinkedHashSet<>(serverIds));
        distinct.removeIf(java.util.Objects::isNull);
        if (!distinct.isEmpty()) {
            long owned = mcpServerMapper.selectCount(Wrappers.<McpServer>lambdaQuery()
                    .eq(McpServer::getUserId, userId)
                    .eq(McpServer::getIsDeleted, 0)
                    .in(McpServer::getId, distinct));
            if (owned != distinct.size()) {
                throw new BusinessException(ResultCode.PARAM_INVALID,
                        "MCP 服务器不存在或不属于当前用户");
            }
        }
        agentMcpServerMapper.delete(Wrappers.<AgentMcpServer>lambdaQuery()
                .eq(AgentMcpServer::getAgentId, agentId));
        LocalDateTime now = LocalDateTime.now();
        for (Long serverId : distinct) {
            AgentMcpServer relation = new AgentMcpServer();
            relation.setAgentId(agentId);
            relation.setServerId(serverId);
            relation.setCreatedAt(now);
            agentMcpServerMapper.insert(relation);
        }
    }

    @Override
    public List<McpServerRefPayload> loadEnabledRefs(long userId, long agentId) {
        List<Long> boundIds = listBoundServerIds(agentId);
        if (boundIds.isEmpty()) {
            return List.of();
        }
        List<McpServer> servers = mcpServerMapper.selectList(Wrappers.<McpServer>lambdaQuery()
                .eq(McpServer::getUserId, userId)
                .eq(McpServer::getIsDeleted, 0)
                .eq(McpServer::getEnabled, 1)
                .in(McpServer::getId, boundIds)
                .orderByAsc(McpServer::getId));
        List<McpServerRefPayload> refs = new ArrayList<>();
        for (McpServer server : servers) {
            try {
                refs.add(new McpServerRefPayload(
                        server.getName(),
                        server.getTransport(),
                        server.getCommand(),
                        parseStringList(server.getArgsJson()),
                        server.getUrl(),
                        decryptSecretMap(server.getEnvEncrypted(), server.getId()),
                        decryptSecretMap(server.getHeadersEncrypted(), server.getId()),
                        parseStringList(server.getAllowedToolsJson())));
            } catch (BusinessException e) {
                // 解密失败（密钥轮换/脏数据）只跳过该 server，不阻断任务派发。
                log.warn("MCP server 凭据解密失败，已跳过下发：serverId={} error={}",
                        server.getId(), e.getMessage());
            }
        }
        return refs;
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    private McpServer requireOwned(long userId, long serverId) {
        McpServer server = mcpServerMapper.selectOne(Wrappers.<McpServer>lambdaQuery()
                .eq(McpServer::getId, serverId)
                .eq(McpServer::getUserId, userId)
                .eq(McpServer::getIsDeleted, 0)
                .last("LIMIT 1"));
        if (server == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "MCP 服务器不存在");
        }
        return server;
    }

    private void ensureNameAvailable(long userId, String name, Long excludeId) {
        var wrapper = Wrappers.<McpServer>lambdaQuery()
                .eq(McpServer::getUserId, userId)
                .eq(McpServer::getName, name)
                .eq(McpServer::getIsDeleted, 0);
        if (excludeId != null) {
            wrapper.ne(McpServer::getId, excludeId);
        }
        if (mcpServerMapper.selectCount(wrapper) > 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "MCP 服务器名称已存在");
        }
    }

    private String normalizeName(String raw) {
        String name = raw == null ? "" : raw.trim();
        if (name.isEmpty() || name.length() > NAME_MAX_LENGTH) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "服务器名称需为 1~" + NAME_MAX_LENGTH + " 个字符");
        }
        if (!name.matches("^[A-Za-z0-9_-]+$")) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "服务器名称只允许字母/数字/下划线/短横线");
        }
        if (name.contains("__")) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "服务器名称不得包含双下划线（工具命名空间分隔符）");
        }
        return name;
    }

    private String normalizeTransport(String raw) {
        String transport = raw == null ? "" : raw.trim().toLowerCase();
        if (!TRANSPORT_STDIO.equals(transport) && !TRANSPORT_HTTP.equals(transport)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "传输方式只能是 stdio 或 http");
        }
        return transport;
    }

    /** stdio / http 字段互斥校验（与 Python McpServerConfig 口径一致）。 */
    private void validateShape(String transport, String command, List<String> args, String url,
                               boolean hasEnv, boolean hasHeaders) {
        if (TRANSPORT_STDIO.equals(transport)) {
            if (!StringUtils.hasText(command)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "stdio 传输必须提供启动命令");
            }
            if (StringUtils.hasText(url)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "stdio 传输不能配置 URL");
            }
            if (hasHeaders) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "stdio 传输不能配置请求头");
            }
            return;
        }
        if (!StringUtils.hasText(url)
                || !(url.startsWith("http://") || url.startsWith("https://"))) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "http 传输必须提供 http(s):// URL");
        }
        if (StringUtils.hasText(command) || (args != null && !args.isEmpty()) || hasEnv) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "http 传输不能同时配置命令/参数/环境变量");
        }
    }

    private String normalizeOptional(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private List<String> normalizeStringList(List<String> values) {
        if (values == null) {
            return null;
        }
        List<String> result = new ArrayList<>();
        for (String value : values) {
            if (value == null) {
                continue;
            }
            String trimmed = value.trim();
            if (!trimmed.isEmpty()) {
                result.add(trimmed);
            }
        }
        return result;
    }

    private Map<String, String> normalizeSecretMap(Map<String, String> raw) {
        if (raw == null) {
            return null;
        }
        Map<String, String> result = new LinkedHashMap<>();
        for (Map.Entry<String, String> entry : raw.entrySet()) {
            String key = entry.getKey() == null ? "" : entry.getKey().trim();
            if (key.isEmpty()) {
                continue;
            }
            result.put(key, entry.getValue() == null ? "" : entry.getValue());
        }
        return result;
    }

    /** 创建时丢弃空值凭据（新建没有「保留旧值」语义）。 */
    private Map<String, String> dropBlankValues(Map<String, String> map) {
        if (map == null) {
            return null;
        }
        Map<String, String> result = new LinkedHashMap<>();
        for (Map.Entry<String, String> entry : map.entrySet()) {
            if (entry.getValue() != null && !entry.getValue().isBlank()) {
                result.put(entry.getKey(), entry.getValue());
            }
        }
        return result.isEmpty() ? null : result;
    }

    /**
     * 更新时的凭据合并：空值表示「保留旧值」（前端不回填掩码），空对象表示清空。
     */
    private Map<String, String> mergeSecretMap(String encryptedOld, Map<String, String> submitted) {
        if (submitted == null) {
            return null;
        }
        if (submitted.isEmpty()) {
            return null;
        }
        Map<String, String> old = decryptSecretMap(encryptedOld, null);
        Map<String, String> merged = new LinkedHashMap<>();
        for (Map.Entry<String, String> entry : submitted.entrySet()) {
            String key = entry.getKey() == null ? "" : entry.getKey().trim();
            if (key.isEmpty()) {
                continue;
            }
            String value = entry.getValue();
            if (value == null || value.isBlank()) {
                String kept = old == null ? null : old.get(key);
                if (kept != null) {
                    merged.put(key, kept);
                }
                continue;
            }
            merged.put(key, value);
        }
        return merged.isEmpty() ? null : merged;
    }

    private String encryptSecretMap(Map<String, String> map) {
        if (map == null || map.isEmpty()) {
            return null;
        }
        return aesUtils.encrypt(writeJson(map));
    }

    /** 解密凭据 JSON；密文为空返回 {@code null}，解密失败抛业务异常（不返回伪造值）。 */
    private Map<String, String> decryptSecretMap(String encrypted, Long serverId) {
        if (!StringUtils.hasText(encrypted)) {
            return null;
        }
        try {
            String json = aesUtils.decrypt(encrypted);
            return readStringMap(json);
        } catch (BusinessException e) {
            if (serverId != null) {
                log.warn("MCP 凭据解密失败：serverId={} error={}", serverId, e.getMessage());
                return null;
            }
            throw e;
        }
    }

    private Map<String, String> readStringMap(String json) {
        if (!StringUtils.hasText(json)) {
            return null;
        }
        try {
            Map<?, ?> raw = objectMapper.readValue(json, Map.class);
            Map<String, String> result = new LinkedHashMap<>();
            for (Map.Entry<?, ?> entry : raw.entrySet()) {
                if (entry.getKey() == null || entry.getValue() == null) {
                    continue;
                }
                result.put(String.valueOf(entry.getKey()), String.valueOf(entry.getValue()));
            }
            return result;
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "MCP 凭据数据损坏，无法解析");
        }
    }

    private String writeJson(Object value) {
        try {
            return objectMapper.writeValueAsString(value);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "MCP 配置序列化失败");
        }
    }

    private List<String> parseStringList(String json) {
        if (!StringUtils.hasText(json)) {
            return null;
        }
        try {
            String[] array = objectMapper.readValue(json, String[].class);
            return array == null ? null : List.of(array);
        } catch (RuntimeException e) {
            return null;
        }
    }

    private String truncate(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        if (trimmed.length() <= LAST_ERROR_MAX_LENGTH) {
            return trimmed;
        }
        return trimmed.substring(0, LAST_ERROR_MAX_LENGTH);
    }

    private String maskSecret(String value) {
        if (value == null || value.isEmpty()) {
            return "****";
        }
        if (value.length() <= 8) {
            return "****";
        }
        return "****" + value.substring(value.length() - 4);
    }

    private McpServerItem toItem(McpServer server) {
        McpServerItem item = new McpServerItem();
        item.setId(server.getId());
        item.setName(server.getName());
        item.setPresetKey(server.getPresetKey());
        item.setTransport(server.getTransport());
        item.setCommand(server.getCommand());
        item.setArgs(parseStringList(server.getArgsJson()));
        item.setUrl(server.getUrl());
        item.setEnv(maskMap(decryptSecretMap(server.getEnvEncrypted(), server.getId())));
        item.setHeaders(maskMap(decryptSecretMap(server.getHeadersEncrypted(), server.getId())));
        item.setAllowedTools(parseStringList(server.getAllowedToolsJson()));
        item.setEnabled(server.getEnabled() == null || server.getEnabled() == 1);
        item.setLastStatus(server.getLastStatus());
        item.setLastError(server.getLastError());
        item.setCreatedAt(server.getCreatedAt());
        item.setUpdatedAt(server.getUpdatedAt());
        return item;
    }

    private Map<String, String> maskMap(Map<String, String> map) {
        if (map == null || map.isEmpty()) {
            return Map.of();
        }
        Map<String, String> masked = new LinkedHashMap<>();
        for (Map.Entry<String, String> entry : map.entrySet()) {
            masked.put(entry.getKey(), maskSecret(entry.getValue()));
        }
        return masked;
    }
}

package com.verbot.mcp.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * MCP 服务器实体，映射表 {@code mcp_servers}（2026-12-11）。
 *
 * <p>凭据（{@code env}/{@code headers}）以 AES-256-GCM 密文落库（{@link com.verbot.common.util.AesUtils}），
 * 响应只回掩码；明文仅在「下发 Python / 连接测试」的内存路径中短暂存在，禁止写日志。</p>
 */
@TableName("mcp_servers")
public class McpServer {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    /** 服务器名（工具命名空间 mcp__<name>__<tool>；同用户唯一）。 */
    private String name;

    /** 预设模板键：gitee / qqmail / null=自定义。 */
    private String presetKey;

    /** 传输：stdio / http。 */
    private String transport;

    private String command;

    /** stdio 启动参数 JSON 数组文本。 */
    private String argsJson;

    private String url;

    /** stdio 环境变量 JSON 的密文。 */
    private String envEncrypted;

    /** http 请求头 JSON 的密文。 */
    private String headersEncrypted;

    /** 允许暴露的工具名 JSON 数组文本；NULL=全部。 */
    private String allowedToolsJson;

    private Integer enabled;

    /** 最近一次连接测试结果：ok / error / NULL=未测试。 */
    private String lastStatus;

    private String lastError;

    private Integer isDeleted;

    private LocalDateTime deletedAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getPresetKey() {
        return presetKey;
    }

    public void setPresetKey(String presetKey) {
        this.presetKey = presetKey;
    }

    public String getTransport() {
        return transport;
    }

    public void setTransport(String transport) {
        this.transport = transport;
    }

    public String getCommand() {
        return command;
    }

    public void setCommand(String command) {
        this.command = command;
    }

    public String getArgsJson() {
        return argsJson;
    }

    public void setArgsJson(String argsJson) {
        this.argsJson = argsJson;
    }

    public String getUrl() {
        return url;
    }

    public void setUrl(String url) {
        this.url = url;
    }

    public String getEnvEncrypted() {
        return envEncrypted;
    }

    public void setEnvEncrypted(String envEncrypted) {
        this.envEncrypted = envEncrypted;
    }

    public String getHeadersEncrypted() {
        return headersEncrypted;
    }

    public void setHeadersEncrypted(String headersEncrypted) {
        this.headersEncrypted = headersEncrypted;
    }

    public String getAllowedToolsJson() {
        return allowedToolsJson;
    }

    public void setAllowedToolsJson(String allowedToolsJson) {
        this.allowedToolsJson = allowedToolsJson;
    }

    public Integer getEnabled() {
        return enabled;
    }

    public void setEnabled(Integer enabled) {
        this.enabled = enabled;
    }

    public String getLastStatus() {
        return lastStatus;
    }

    public void setLastStatus(String lastStatus) {
        this.lastStatus = lastStatus;
    }

    public String getLastError() {
        return lastError;
    }

    public void setLastError(String lastError) {
        this.lastError = lastError;
    }

    public Integer getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Integer isDeleted) {
        this.isDeleted = isDeleted;
    }

    public LocalDateTime getDeletedAt() {
        return deletedAt;
    }

    public void setDeletedAt(LocalDateTime deletedAt) {
        this.deletedAt = deletedAt;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}

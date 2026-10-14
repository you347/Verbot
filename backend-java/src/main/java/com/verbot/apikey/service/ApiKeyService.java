package com.verbot.apikey.service;

import com.verbot.apikey.dto.request.ApiKeyCreateRequest;
import com.verbot.apikey.dto.request.ApiKeyUpdateRequest;
import com.verbot.apikey.dto.response.ApiKeyItem;

import java.util.List;

/**
 * API Key 服务接口。
 *
 * <p>用途：API Key 增删改查；密文 AES-256-GCM 加密存储，对外只返回掩码。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第四节（tag: apikey）；
 * {@code database/schema.sql} api_keys 表；{@code doc/安全沙箱设计.md §五}（API Key 安全策略）。</p>
 *
 * <p>隔离约束：所有方法从 Sa-Token 当前登录态取 userId，一切查询/写入强制带
 * {@code user_id} 过滤，防止越权访问他人密钥。</p>
 */
public interface ApiKeyService {

    /** 获取当前用户全部 API Key（仅掩码）。 */
    List<ApiKeyItem> list();

    /** 新建 API Key（明文加密后存储，返回掩码）。 */
    ApiKeyItem create(ApiKeyCreateRequest request);

    /** 更新 API Key 的别名 / 模型 / base_url / 启用状态。 */
    ApiKeyItem update(long keyId, ApiKeyUpdateRequest request);

    /** 删除 API Key；被 Agent 绑定时拒绝（先解除绑定）。 */
    void delete(long keyId);
}

package com.verbot.apikey.service;

import org.springframework.stereotype.Service;

/**
 * API Key 模块服务（空骨架）。
 *
 * <p>用途：承载 API Key 的增删改查与加解密，对应表 {@code api_keys}。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第四节（tag: apikey）；
 * {@code database/schema.sql} api_keys 表（encrypted_key / key_mask / provider / model_name ...）。</p>
 *
 * <p>TODO(P1)：实现列表/新建/更新/删除；新建时生成 key_mask 与 AES-256-GCM 密文；
 * agent_configs.api_key_id 对 api_keys 为 RESTRICT，删除前需校验是否被 Agent 引用。
 * 本文件为骨架，未包含任何方法或伪造数据。</p>
 */
@Service
public class ApiKeyService {
}
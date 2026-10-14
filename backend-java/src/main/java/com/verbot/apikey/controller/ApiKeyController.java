package com.verbot.apikey.controller;

import com.verbot.apikey.dto.request.ApiKeyCreateRequest;
import com.verbot.apikey.dto.request.ApiKeyUpdateRequest;
import com.verbot.apikey.dto.response.ApiKeyItem;
import com.verbot.apikey.service.ApiKeyService;
import com.verbot.common.api.ApiResponse;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * API Key 模块接口，路径与 {@code contracts/openapi/java-api.yaml} 第四节严格一致。
 *
 * <p>鉴权：全部需登录（{@code SaTokenConfig} 统一拦截 {@code /api/v1/**}）；
 * 未登录返回 40101。响应 <b>只回掩码 key_mask，不回明文/密文</b>。</p>
 *
 * <p>路径段为 snake_case（{@code api_keys}），不是 {@code api-keys}（ADR §7 / D5）。</p>
 */
@RestController
@RequestMapping("/api/v1/api_keys")
public class ApiKeyController {

    private final ApiKeyService apiKeyService;

    public ApiKeyController(ApiKeyService apiKeyService) {
        this.apiKeyService = apiKeyService;
    }

    /** GET /api/v1/api_keys —— 密钥列表（仅掩码）。 */
    @GetMapping
    public ApiResponse<List<ApiKeyItem>> list() {
        return ApiResponse.ok(apiKeyService.list());
    }

    /** POST /api/v1/api_keys —— 新建密钥。 */
    @PostMapping
    public ApiResponse<ApiKeyItem> create(@Valid @RequestBody ApiKeyCreateRequest request) {
        return ApiResponse.ok(apiKeyService.create(request));
    }

    /** PUT /api/v1/api_keys/{key_id} —— 更新密钥信息。 */
    @PutMapping("/{key_id}")
    public ApiResponse<ApiKeyItem> update(@PathVariable("key_id") long keyId,
                                          @Valid @RequestBody ApiKeyUpdateRequest request) {
        return ApiResponse.ok(apiKeyService.update(keyId, request));
    }

    /** DELETE /api/v1/api_keys/{key_id} —— 删除密钥（被 Agent 绑定时拒绝）。 */
    @DeleteMapping("/{key_id}")
    public ApiResponse<Void> delete(@PathVariable("key_id") long keyId) {
        apiKeyService.delete(keyId);
        return ApiResponse.ok();
    }
}

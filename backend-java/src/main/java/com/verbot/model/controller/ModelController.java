package com.verbot.model.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.model.dto.request.ModelCreateRequest;
import com.verbot.model.dto.request.ModelUpdateRequest;
import com.verbot.model.dto.response.ModelItem;
import com.verbot.model.dto.response.ModelTestResult;
import com.verbot.model.service.ModelConnectionService;
import com.verbot.model.service.ModelService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * 模型管理接口，路径与 {@code contracts/openapi/java-api.yaml} 第四节（models）一致。
 *
 * <p>鉴权：全部需登录（{@code SaTokenConfig} 统一拦截 {@code /api/v1/**}）；
 * 未登录返回 40101。响应不含任何密钥。</p>
 */
@RestController
@RequestMapping("/api/v1/models")
public class ModelController {

    private final ModelService modelService;
    private final ModelConnectionService modelConnectionService;

    public ModelController(ModelService modelService, ModelConnectionService modelConnectionService) {
        this.modelService = modelService;
        this.modelConnectionService = modelConnectionService;
    }

    /** GET /api/v1/models —— 模型列表（默认只含启用项）。 */
    @GetMapping
    public ApiResponse<List<ModelItem>> list(
            @RequestParam(value = "include_inactive", defaultValue = "false") boolean includeInactive) {
        return ApiResponse.ok(modelService.list(includeInactive));
    }

    /** POST /api/v1/models —— 添加模型。 */
    @PostMapping
    public ApiResponse<ModelItem> create(@Valid @RequestBody ModelCreateRequest request) {
        return ApiResponse.ok(modelService.create(request));
    }

    /** PUT /api/v1/models/{model_id} —— 更新模型。 */
    @PutMapping("/{model_id}")
    public ApiResponse<ModelItem> update(@PathVariable("model_id") long modelId,
                                         @Valid @RequestBody ModelUpdateRequest request) {
        return ApiResponse.ok(modelService.update(modelId, request));
    }

    /** DELETE /api/v1/models/{model_id} —— 删除模型（被 Agent 引用时拒绝）。 */
    @DeleteMapping("/{model_id}")
    public ApiResponse<Void> delete(@PathVariable("model_id") long modelId) {
        modelService.delete(modelId);
        return ApiResponse.ok();
    }

    /**
     * POST /api/v1/models/{model_id}/test —— 连接测试（首次引导 / 模型设置）。
     * 返回可行动结果（ok / unreachable / invalid_key / model_not_found 等），不泄露密钥。
     */
    @PostMapping("/{model_id}/test")
    public ApiResponse<ModelTestResult> test(@PathVariable("model_id") long modelId) {
        return ApiResponse.ok(modelConnectionService.test(modelId));
    }
}

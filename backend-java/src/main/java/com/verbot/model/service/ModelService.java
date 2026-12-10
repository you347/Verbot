package com.verbot.model.service;

import com.verbot.model.dto.request.ModelCreateRequest;
import com.verbot.model.dto.request.ModelUpdateRequest;
import com.verbot.model.dto.response.ModelItem;

import java.util.List;

/**
 * 模型管理服务：用户私有模型的增删改查。
 */
public interface ModelService {

    /**
     * 查询当前用户的模型列表。
     *
     * @param includeInactive 是否包含停用模型（设置页传 true；输入条/选择器默认只看启用项）
     */
    List<ModelItem> list(boolean includeInactive);

    ModelItem create(ModelCreateRequest request);

    ModelItem update(long modelId, ModelUpdateRequest request);

    void delete(long modelId);
}

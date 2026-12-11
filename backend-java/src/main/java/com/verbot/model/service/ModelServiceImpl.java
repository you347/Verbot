package com.verbot.model.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.model.dto.request.ModelCreateRequest;
import com.verbot.model.dto.request.ModelUpdateRequest;
import com.verbot.model.dto.response.ModelItem;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Set;

/**
 * 模型管理服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：一切查询/写入强制带 {@code user_id}；越权访问一律 404；</li>
 *   <li>{@code api_key_id} 必须归属当前用户，且建后不可改；{@code provider} 从 Key 复制；</li>
 *   <li>同一 {@code (user_id, api_key_id, model_name)} 唯一（预检 + 唯一键兜底）；</li>
 *   <li>删除保护：被未软删 Agent 引用的模型禁止删除（{@link ResultCode#FORBIDDEN} 40301）；
 *       停用允许，但派发时由 Agent 服务显式拒绝；</li>
 *   <li>响应只回模型元信息，不含任何密钥。</li>
 * </ul>
 */
@Service
public class ModelServiceImpl implements ModelService {

    private final ModelMapper modelMapper;

    private final ApiKeyMapper apiKeyMapper;

    private final AgentMapper agentMapper;

    public ModelServiceImpl(ModelMapper modelMapper, ApiKeyMapper apiKeyMapper, AgentMapper agentMapper) {
        this.modelMapper = modelMapper;
        this.apiKeyMapper = apiKeyMapper;
        this.agentMapper = agentMapper;
    }

    @Override
    public List<ModelItem> list(boolean includeInactive) {
        long userId = requireLoginUserId();
        var wrapper = Wrappers.<Model>lambdaQuery().eq(Model::getUserId, userId);
        if (!includeInactive) {
            wrapper.eq(Model::getIsActive, true);
        }
        wrapper.orderByAsc(Model::getSortOrder).orderByAsc(Model::getId);
        return modelMapper.selectList(wrapper).stream().map(this::toItem).toList();
    }

    @Override
    @Transactional
    public ModelItem create(ModelCreateRequest request) {
        long userId = requireLoginUserId();
        ApiKey apiKey = findOwnedApiKey(userId, request.getApiKeyId());
        if (apiKey == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "API Key 不存在或不属于当前用户");
        }
        String modelName = request.getModelName().trim();
        long duplicated = modelMapper.selectCount(Wrappers.<Model>lambdaQuery()
                .eq(Model::getUserId, userId)
                .eq(Model::getApiKeyId, apiKey.getId())
                .eq(Model::getModelName, modelName));
        if (duplicated > 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "该 API Key 下已存在同名模型");
        }

        Model entity = new Model();
        entity.setUserId(userId);
        entity.setApiKeyId(apiKey.getId());
        entity.setProvider(apiKey.getProvider());
        entity.setModelName(modelName);
        entity.setDisplayName(request.getDisplayName().trim());
        entity.setBaseUrl(normalizeBaseUrl(request.getBaseUrl()));
        entity.setContextWindow(request.getContextWindow() == null ? 128000 : request.getContextWindow());
        boolean enableThinking = Boolean.TRUE.equals(request.getEnableThinking());
        entity.setSupportsVision(Boolean.TRUE.equals(request.getSupportsVision()));
        entity.setEnableThinking(enableThinking);
        String thinkingMode = normalizeThinkingMode(request.getThinkingMode(), enableThinking);
        entity.setThinkingMode(thinkingMode);
        entity.setThinkingLevels(normalizeThinkingLevels(request.getThinkingLevels(), thinkingMode));
        entity.setThinkingBudgetMax(request.getThinkingBudgetMax());
        entity.setIsActive(request.getIsActive() == null || request.getIsActive());
        entity.setSortOrder(request.getSortOrder() == null ? 0 : request.getSortOrder());
        try {
            modelMapper.insert(entity);
        } catch (DuplicateKeyException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "该 API Key 下已存在同名模型");
        }
        return toItem(entity);
    }

    @Override
    @Transactional
    public ModelItem update(long modelId, ModelUpdateRequest request) {
        long userId = requireLoginUserId();
        findOwnedModel(userId, modelId);

        Model update = new Model();
        update.setId(modelId);
        boolean changed = false;
        if (request.getDisplayName() != null) {
            update.setDisplayName(request.getDisplayName().trim());
            changed = true;
        }
        if (request.getBaseUrl() != null) {
            update.setBaseUrl(normalizeBaseUrl(request.getBaseUrl()));
            changed = true;
        }
        if (request.getContextWindow() != null) {
            update.setContextWindow(request.getContextWindow());
            changed = true;
        }
        if (request.getThinkingMode() != null) {
            update.setThinkingMode(normalizeThinkingMode(request.getThinkingMode(), false));
            changed = true;
        }
        if (request.getThinkingLevels() != null) {
            update.setThinkingLevels(normalizeThinkingLevels(request.getThinkingLevels(), null));
            changed = true;
        }
        if (request.getThinkingBudgetMax() != null) {
            update.setThinkingBudgetMax(request.getThinkingBudgetMax());
            changed = true;
        }
        if (request.getSupportsVision() != null) {
            update.setSupportsVision(request.getSupportsVision());
            changed = true;
        }
        if (request.getEnableThinking() != null) {
            update.setEnableThinking(request.getEnableThinking());
            changed = true;
        }
        if (request.getIsActive() != null) {
            update.setIsActive(request.getIsActive());
            changed = true;
        }
        if (request.getSortOrder() != null) {
            update.setSortOrder(request.getSortOrder());
            changed = true;
        }
        if (changed) {
            modelMapper.updateById(update);
        }
        return toItem(findOwnedModel(userId, modelId));
    }

    @Override
    @Transactional
    public void delete(long modelId) {
        long userId = requireLoginUserId();
        findOwnedModel(userId, modelId);
        long boundAgents = agentMapper.selectCount(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getModelId, modelId)
                .eq(Agent::getIsDeleted, false));
        if (boundAgents > 0) {
            throw new BusinessException(ResultCode.FORBIDDEN, "该模型已被 Agent 引用，请先为这些 Agent 更换模型");
        }
        modelMapper.deleteById(modelId);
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

    private ApiKey findOwnedApiKey(long userId, Long apiKeyId) {
        if (apiKeyId == null) {
            return null;
        }
        return apiKeyMapper.selectOne(Wrappers.<ApiKey>lambdaQuery()
                .eq(ApiKey::getId, apiKeyId)
                .eq(ApiKey::getUserId, userId)
                .last("LIMIT 1"));
    }

    private Model findOwnedModel(long userId, long modelId) {
        Model model = modelMapper.selectOne(Wrappers.<Model>lambdaQuery()
                .eq(Model::getId, modelId)
                .eq(Model::getUserId, userId)
                .last("LIMIT 1"));
        if (model == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "模型不存在");
        }
        return model;
    }

    /** 空串归一为 {@code null}（表示继承 API Key 的 base_url）。 */
    private String normalizeBaseUrl(String baseUrl) {
        if (!StringUtils.hasText(baseUrl)) {
            return null;
        }
        return baseUrl.trim();
    }

    /** 思考档位合法值（顺序即 UI 顺序）。 */
    private static final List<String> THINKING_LEVELS =
            List.of("off", "low", "medium", "high", "xhigh");

    private static final Set<String> THINKING_MODES =
            Set.of("none", "enable_thinking", "reasoning_effort", "thinking_budget");

    /**
     * 归一思考形态：非法/空 → none；开启 thinking 但未指定形态 → enable_thinking。
     * {@code enableThinking=false} 且未显式指定形态时保持 none。
     */
    private String normalizeThinkingMode(String mode, boolean enableThinking) {
        String value = StringUtils.hasText(mode) ? mode.trim() : "";
        if (!THINKING_MODES.contains(value)) {
            value = "none";
        }
        if ("none".equals(value) && enableThinking) {
            return "enable_thinking";
        }
        return value;
    }

    /**
     * 归一档位 CSV：过滤非法值、去重、按固定顺序排列。
     * {@code mode} 为空表示调用方未同时改形态（更新场景），此时只清洗档位本身。
     */
    private String normalizeThinkingLevels(List<String> levels, String mode) {
        if ("none".equals(mode)) {
            return "";
        }
        List<String> cleaned = new ArrayList<>();
        if (levels != null) {
            for (String level : levels) {
                String value = level == null ? "" : level.trim();
                if (THINKING_LEVELS.contains(value) && !cleaned.contains(value)) {
                    cleaned.add(value);
                }
            }
        }
        if (cleaned.isEmpty() && ("enable_thinking".equals(mode) || "thinking_budget".equals(mode))) {
            cleaned.addAll(THINKING_LEVELS);
        }
        if (cleaned.isEmpty() && "reasoning_effort".equals(mode)) {
            cleaned.addAll(List.of("low", "medium", "high"));
        }
        cleaned.sort(Comparator.comparingInt(THINKING_LEVELS::indexOf));
        return String.join(",", cleaned);
    }

    /** CSV → 列表；空串返回空列表。 */
    private List<String> parseThinkingLevels(String csv) {
        if (!StringUtils.hasText(csv)) {
            return List.of();
        }
        List<String> out = new ArrayList<>();
        for (String part : csv.split(",")) {
            String value = part.trim();
            if (!value.isEmpty()) {
                out.add(value);
            }
        }
        return out;
    }

    private ModelItem toItem(Model model) {
        ModelItem item = new ModelItem();
        item.setId(model.getId());
        item.setApiKeyId(model.getApiKeyId());
        item.setProvider(model.getProvider());
        item.setModelName(model.getModelName());
        item.setDisplayName(model.getDisplayName());
        item.setBaseUrl(model.getBaseUrl());
        item.setContextWindow(model.getContextWindow());
        item.setSupportsVision(model.getSupportsVision());
        item.setEnableThinking(model.getEnableThinking());
        item.setThinkingMode(model.getThinkingMode());
        item.setThinkingLevels(parseThinkingLevels(model.getThinkingLevels()));
        item.setThinkingBudgetMax(model.getThinkingBudgetMax());
        item.setIsActive(model.getIsActive());
        item.setSortOrder(model.getSortOrder());
        item.setCreatedAt(model.getCreatedAt());
        return item;
    }
}

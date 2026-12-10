package com.verbot.apikey.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.apikey.dto.request.ApiKeyCreateRequest;
import com.verbot.apikey.dto.request.ApiKeyUpdateRequest;
import com.verbot.apikey.dto.response.ApiKeyItem;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/**
 * API Key 服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：一切查询/写入强制带 {@code user_id}；越权访问一律 404 {@code NOT_FOUND}；</li>
 *   <li>加密：明文经 {@link AesUtils}（AES-256-GCM）加密后写入 {@code encrypted_key}，
 *       主密钥由环境变量注入，明文只在内存短暂存在，<b>不落盘、不写日志、不回显</b>；</li>
 *   <li>掩码：新建时生成 {@code key_mask}（如 {@code sk-****abcd}），响应只回掩码；</li>
 *   <li>删除保护：{@code agent_configs.api_key_id} 对 {@code api_keys} 为 {@code ON DELETE RESTRICT}，
 *       删除前先校验是否被 Agent 绑定，命中则拒绝（不依赖数据库外键抛错兜底）。</li>
 * </ul>
 *
 * <p>错误码说明：契约对「密钥被 Agent 绑定」标注 HTTP 409，但冻结码表（{@code P1落地设计.md §9.1}）
 * <b>无 409 语义的业务码，且明令不得新增码值</b>；故本实现复用 {@link ResultCode#FORBIDDEN}
 * （40301，HTTP 403）承载「被引用不可删」语义。此为契约与冻结码表的既有冲突，
 * 已在交接报告中登记，待契约负责人（B）确认后统一（改契约响应码或走 ADR 新增决策）。</p>
 */
@Service
public class ApiKeyServiceImpl implements ApiKeyService {

    /** 掩码保留的前缀长度。 */
    private static final int MASK_PREFIX_LEN = 3;

    /** 掩码保留的后缀长度。 */
    private static final int MASK_SUFFIX_LEN = 4;

    /** 掩码占位串。 */
    private static final String MASK_FILLER = "****";

    private final ApiKeyMapper apiKeyMapper;

    private final AgentMapper agentMapper;

    private final ModelMapper modelMapper;

    private final AesUtils aesUtils;

    public ApiKeyServiceImpl(ApiKeyMapper apiKeyMapper, AgentMapper agentMapper,
                             ModelMapper modelMapper, AesUtils aesUtils) {
        this.apiKeyMapper = apiKeyMapper;
        this.agentMapper = agentMapper;
        this.modelMapper = modelMapper;
        this.aesUtils = aesUtils;
    }

    @Override
    public List<ApiKeyItem> list() {
        long userId = requireLoginUserId();
        return apiKeyMapper.selectList(Wrappers.<ApiKey>lambdaQuery()
                        .eq(ApiKey::getUserId, userId)
                        .orderByDesc(ApiKey::getCreatedAt))
                .stream().map(this::toItem).toList();
    }

    @Override
    @Transactional
    public ApiKeyItem create(ApiKeyCreateRequest request) {
        long userId = requireLoginUserId();

        String plainKey = request.getApiKey().trim();
        ApiKey entity = new ApiKey();
        entity.setUserId(userId);
        entity.setProvider(request.getProvider().trim());
        entity.setAlias(request.getAlias().trim());
        entity.setEncryptedKey(aesUtils.encrypt(plainKey));
        entity.setKeyMask(maskKey(plainKey));
        entity.setModelName(request.getModelName().trim());
        entity.setBaseUrl(request.getBaseUrl());
        entity.setIsActive(Boolean.TRUE);
        apiKeyMapper.insert(entity);
        return toItem(entity);
    }

    @Override
    @Transactional
    public ApiKeyItem update(long keyId, ApiKeyUpdateRequest request) {
        long userId = requireLoginUserId();
        findOwnedKey(userId, keyId);

        ApiKey update = new ApiKey();
        update.setId(keyId);
        boolean changed = false;
        if (request.getAlias() != null) {
            update.setAlias(request.getAlias().trim());
            changed = true;
        }
        if (request.getModelName() != null) {
            update.setModelName(request.getModelName().trim());
            changed = true;
        }
        if (request.getBaseUrl() != null) {
            update.setBaseUrl(request.getBaseUrl());
            changed = true;
        }
        if (request.getIsActive() != null) {
            update.setIsActive(request.getIsActive());
            changed = true;
        }
        if (changed) {
            apiKeyMapper.updateById(update);
        }
        return toItem(findOwnedKey(userId, keyId));
    }

    @Override
    @Transactional
    public void delete(long keyId) {
        long userId = requireLoginUserId();
        findOwnedKey(userId, keyId);

        // Key → Model → Agent 三重引用：先看模型层，再看到 Agent 的直绑，逐层给明确错误。
        long boundModels = modelMapper.selectCount(Wrappers.<Model>lambdaQuery()
                .eq(Model::getApiKeyId, keyId)
                .eq(Model::getUserId, userId));
        if (boundModels > 0) {
            throw new BusinessException(ResultCode.FORBIDDEN, "该 API Key 已关联模型，请先删除关联模型");
        }
        long boundAgents = agentMapper.selectCount(Wrappers.<Agent>lambdaQuery()
                .eq(Agent::getApiKeyId, keyId));
        if (boundAgents > 0) {
            throw new BusinessException(ResultCode.FORBIDDEN, "该 API Key 已被 Agent 绑定，请先解除绑定");
        }
        apiKeyMapper.deleteById(keyId);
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

    private ApiKey findOwnedKey(long userId, long keyId) {
        ApiKey key = apiKeyMapper.selectOne(Wrappers.<ApiKey>lambdaQuery()
                .eq(ApiKey::getId, keyId)
                .eq(ApiKey::getUserId, userId)
                .last("LIMIT 1"));
        if (key == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "API Key 不存在");
        }
        return key;
    }

    /**
     * 生成密钥掩码：保留前 {@value #MASK_PREFIX_LEN} 与后 {@value #MASK_SUFFIX_LEN} 位，
     * 中间以 {@code ****} 填充；过短的密钥整体隐藏，避免泄露。
     */
    private String maskKey(String plainKey) {
        if (plainKey.length() <= MASK_PREFIX_LEN + MASK_SUFFIX_LEN) {
            return MASK_FILLER;
        }
        String prefix = plainKey.substring(0, MASK_PREFIX_LEN);
        String suffix = plainKey.substring(plainKey.length() - MASK_SUFFIX_LEN);
        return prefix + MASK_FILLER + suffix;
    }

    private ApiKeyItem toItem(ApiKey key) {
        ApiKeyItem item = new ApiKeyItem();
        item.setId(key.getId());
        item.setProvider(key.getProvider());
        item.setAlias(key.getAlias());
        item.setKeyMask(key.getKeyMask());
        item.setModelName(key.getModelName());
        item.setBaseUrl(key.getBaseUrl());
        item.setIsActive(key.getIsActive());
        item.setCreatedAt(key.getCreatedAt());
        return item;
    }
}

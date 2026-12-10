package com.verbot.agent.support;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Agent;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;

/**
 * 派发/启动时的 Agent 模型解析（model_id → models 行）。
 *
 * <p>统一口径：{@code model_id} 为空表示旧口径（全局默认模型），返回 {@code null} 不阻断；
 * 有绑定但模型被删/停用则显式拒绝，避免静默回落全局模型造成「假切换」。</p>
 */
public final class AgentModelResolver {

    private AgentModelResolver() {
    }

    /**
     * 解析 Agent 绑定的模型。
     *
     * @param modelMapper 模型 Mapper（纯单测未注入时可为 null；此时有绑定即视为模型不可用）
     * @param userId      当前用户（多租户隔离）
     * @param agent       待派发的 Agent
     * @return 模型行；{@code agent.modelId == null} 时返回 {@code null}（旧口径）
     */
    public static Model resolveForDispatch(ModelMapper modelMapper, long userId, Agent agent) {
        if (agent.getModelId() == null) {
            return null;
        }
        Model model = modelMapper == null ? null : modelMapper.selectOne(Wrappers.<Model>lambdaQuery()
                .eq(Model::getId, agent.getModelId())
                .eq(Model::getUserId, userId)
                .last("LIMIT 1"));
        if (model == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "Agent 绑定的模型不存在，请重新选择模型");
        }
        if (!Boolean.TRUE.equals(model.getIsActive())) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "Agent 绑定的模型已停用，请重新选择模型");
        }
        return model;
    }
}

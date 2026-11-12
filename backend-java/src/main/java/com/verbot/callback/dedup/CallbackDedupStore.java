package com.verbot.callback.dedup;

import com.verbot.callback.entity.CallbackDedup;
import com.verbot.callback.mapper.CallbackDedupMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

/**
 * 回调幂等 claim（P5/V1，闭合 F1）。
 *
 * <p>语义：{@code INSERT INTO callback_dedup(op, request_id, task_id)} 成功即首次处理；
 * 唯一键冲突（MySQL 1062 → {@link DuplicateKeyException}）即重复投递。
 * 不再依赖 {@code system_logs.message} 的先查后写（存在并发竞态窗口）。</p>
 *
 * <p>事务：本类不声明 {@code @Transactional}，claim 加入调用方（{@code CallbackServiceImpl}
 * 类级默认 {@code REQUIRED}）的同一事务；业务写入回滚时 claim 一并回滚，同键可重试。</p>
 *
 * <p>{@code request_id} 为空/空白时不 claim、返回 {@code true}（保持旧行为），并记录
 * {@code no_request_id} 日志。</p>
 */
@Component
public class CallbackDedupStore {

    private static final Logger log = LoggerFactory.getLogger(CallbackDedupStore.class);

    private final CallbackDedupMapper callbackDedupMapper;

    public CallbackDedupStore(CallbackDedupMapper callbackDedupMapper) {
        this.callbackDedupMapper = callbackDedupMapper;
    }

    /**
     * 尝试认领一次回调。
     *
     * @param op        回调操作名（与旧 skipIfDuplicate 的 op 一致）
     * @param requestId Python 生成的幂等键；为空时跳过 claim
     * @param taskId    关联任务 ID，可为空
     * @return {@code true}=首次处理（或无需幂等），{@code false}=重复投递
     */
    public boolean claim(String op, String requestId, Long taskId) {
        if (!StringUtils.hasText(requestId)) {
            log.info("回调未携带 request_id，按旧行为直接处理（no_request_id）：op={}", op);
            return true;
        }
        CallbackDedup dedup = new CallbackDedup();
        dedup.setOp(op);
        dedup.setRequestId(requestId.trim());
        dedup.setTaskId(taskId);
        try {
            callbackDedupMapper.insert(dedup);
            return true;
        } catch (DuplicateKeyException e) {
            log.warn("回调重复投递（callback_dedup 命中）：op={} request_id={}", op, requestId);
            return false;
        }
    }
}

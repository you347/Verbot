package com.verbot.callback.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.callback.entity.CallbackDedup;

/**
 * 回调幂等账本数据访问，表 {@code callback_dedup}（P5/V1）。
 *
 * <p>只使用 {@link BaseMapper#insert(Object)}：插入成功即 claim 成功；
 * 复合主键 {@code (op, request_id)} 冲突时由 Spring 转换为
 * {@link org.springframework.dao.DuplicateKeyException}，调用方据此判定重复投递。</p>
 */
public interface CallbackDedupMapper extends BaseMapper<CallbackDedup> {
}

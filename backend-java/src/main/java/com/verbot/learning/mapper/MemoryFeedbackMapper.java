package com.verbot.learning.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.learning.entity.MemoryFeedback;

import org.apache.ibatis.annotations.Insert;

/**
 * {@code memory_feedback} 反馈审计账本数据访问（LA-1）。
 *
 * <p>{@link #insertIgnore(MemoryFeedback)} 依赖唯一键
 * {@code uk_memory_feedback_once (task_id, memory_type, memory_id, signal)}：
 * 同任务同记忆同信号重复提交返回 0（幂等命中，不重复应用）。</p>
 */
public interface MemoryFeedbackMapper extends BaseMapper<MemoryFeedback> {

    @Insert("INSERT IGNORE INTO memory_feedback "
            + "(user_id, task_id, run_id, agent_id, memory_type, memory_id, `signal`, "
            + "delta, utility_after, created_at) "
            + "VALUES (#{userId}, #{taskId}, #{runId}, #{agentId}, #{memoryType}, "
            + "#{memoryId}, #{signal}, #{delta}, #{utilityAfter}, #{createdAt})")
    int insertIgnore(MemoryFeedback feedback);
}

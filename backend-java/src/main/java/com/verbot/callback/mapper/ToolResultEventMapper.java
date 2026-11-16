package com.verbot.callback.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.callback.entity.ToolResultEvent;

/**
 * 工具结果账本数据访问，表 {@code tool_result_events}（P6/A1）。
 *
 * <p>只提供 INSERT/SELECT 语义的使用；账本的「只追加」由调用侧约定保证
 * （{@code CallbackServiceImpl.callbackToolResult} 只调 {@code insert}）。</p>
 */
public interface ToolResultEventMapper extends BaseMapper<ToolResultEvent> {
}

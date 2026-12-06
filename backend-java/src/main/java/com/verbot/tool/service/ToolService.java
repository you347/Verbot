package com.verbot.tool.service;

import com.verbot.tool.dto.response.ToolDetail;
import com.verbot.tool.dto.response.ToolListItem;

import java.util.List;

/** 原子工具目录（只读）。 */
public interface ToolService {
    List<ToolListItem> list();
    ToolDetail getDetail(long toolId);
}

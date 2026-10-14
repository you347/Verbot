package com.verbot.workspace.service;

import com.verbot.common.api.PageResult;
import com.verbot.workspace.dto.request.WorkspaceCreateRequest;
import com.verbot.workspace.dto.response.WorkspaceItem;

/**
 * 工作区服务，路径与 {@code contracts/openapi/java-api.yaml}「五·二、工作区接口」一致。
 *
 * <p>职责：工作区列表 / 创建，以及创建 Agent 时所需的「默认工作区」解析与归属校验。
 * 多用户隔离：所有读写强制带 {@code user_id}。</p>
 */
public interface WorkspaceService {

    /** 获取当前登录用户的工作区列表（不含已删除）。 */
    PageResult<WorkspaceItem> list(int page, int size);

    /** 为当前登录用户创建新工作区（name 在同一用户下唯一）。 */
    WorkspaceItem create(WorkspaceCreateRequest request);

    /**
     * 取用户默认工作区 ID；不存在则自动创建（名为 {@code default}）。
     *
     * <p>用于创建 Agent 时缺省绑定工作区，保证「同一用户 → 至少一个工作区」。</p>
     */
    Long getOrCreateDefaultWorkspaceId(long userId);

    /**
     * 校验工作区存在且属于该用户，返回其 ID。
     *
     * <p>{@code workspaceId} 为 {@code null} 时返回 {@code null}（不校验）。
     * 不存在或不属于该用户时抛 404（不泄露他人工作区是否存在）。</p>
     */
    Long requireOwnedWorkspaceId(long userId, Long workspaceId);
}
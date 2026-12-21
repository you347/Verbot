package com.verbot.project.service;

import com.verbot.project.dto.request.ProjectCreateRequest;
import com.verbot.project.dto.request.ProjectUpdateRequest;
import com.verbot.project.dto.response.ProjectItem;
import com.verbot.project.entity.Project;

import java.util.List;

/**
 * 项目服务（2026-12-11）：项目 = 本地文件夹工作区，会话挂在项目下。
 */
public interface ProjectService {

    /** 项目列表（按置顶、排序、更新时间）；默认不含归档项目。 */
    List<ProjectItem> list(boolean includeArchived);

    /** 创建项目；工作区必须是允许根下已存在的目录，同路径不可重复。 */
    ProjectItem create(ProjectCreateRequest request);

    /** 改名 / 置顶 / 归档；未归档系统项目不可修改。 */
    ProjectItem update(long projectId, ProjectUpdateRequest request);

    /** 软删项目，其下会话移入「未归档」；未归档系统项目不可删除。 */
    void delete(long projectId);

    /**
     * 新建任务时校验项目：必须归属当前用户、非未归档、未归档（archived）。
     *
     * @throws com.verbot.common.exception.BusinessException 404 / 400
     */
    Project requireTaskProject(long userId, long projectId);

    /** 按工作区路径找项目（兼容只传 workspace_path 的老调用方）；找不到返回 null。 */
    Project findByWorkspace(long userId, String workspacePath);

    /**
     * LA-13：读取项目关联文件夹中的**非主文件夹**路径（会话创建继承用）。
     * 旧项目 folders=NULL 返回空列表。
     */
    List<String> secondaryFolders(Project project);
}

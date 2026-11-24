package com.verbot.team.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.team.dto.request.TeamTemplateCreateRequest;
import com.verbot.team.dto.request.TeamTemplateUpdateRequest;
import com.verbot.team.dto.response.TeamTemplateDeleteData;
import com.verbot.team.dto.response.TeamTemplateDetail;
import com.verbot.team.dto.response.TeamTemplateItem;
import com.verbot.team.dto.response.TeamTemplateUseData;
import com.verbot.team.service.TeamTemplateService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 团队模板接口（WB-19 Stage C3，additive，owner-only，登录态）。
 *
 * <p>端点（与卡 §3 冻结一致）：</p>
 * <ul>
 *   <li>{@code POST /api/v1/team-templates}：从已确认团队任务保存模板
 *       （请求 {@code {task_id,name,description?}}；服务端读 {@code work_reports(status='team_plan')}
 *       快照，不信任客户端 plan）；</li>
 *   <li>{@code GET /api/v1/team-templates}：分页列表（名称/描述/来源任务/use_count/last_used_at）；</li>
 *   <li>{@code GET /api/v1/team-templates/{id}}：详情（含 plan 供预览）；</li>
 *   <li>{@code PUT /api/v1/team-templates/{id}}：改 name/description/plan（plan 仍校验形态）；</li>
 *   <li>{@code DELETE /api/v1/team-templates/{id}}：软删；</li>
 *   <li>{@code POST /api/v1/team-templates/{id}/use}：use_count+1 / last_used_at（仅统计）。</li>
 * </ul>
 *
 * <p>错误口径（复用全局异常处理，不新增错误码）：任务/模板不存在、越权、已软删 → HTTP 404
 * + 40401；未确认团队方案或参数/plan 形态非法 → HTTP 400 + 40001（message 前缀为稳定
 * reason_code，如 {@code team_plan_missing/invalid_request}）。使用模板建团队仍走既有
 * {@code POST /tasks/{task_id}/team-plan/confirm}，本控制器<b>不提供自动执行端点</b>。</p>
 */
@RestController
@RequestMapping("/api/v1/team-templates")
public class TeamTemplateController {

    private final TeamTemplateService teamTemplateService;

    public TeamTemplateController(TeamTemplateService teamTemplateService) {
        this.teamTemplateService = teamTemplateService;
    }

    @PostMapping
    public ApiResponse<TeamTemplateDetail> create(
            @Valid @RequestBody TeamTemplateCreateRequest request) {
        return ApiResponse.ok(teamTemplateService.create(request));
    }

    @GetMapping
    public ApiResponse<PageResult<TeamTemplateItem>> list(
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size) {
        return ApiResponse.ok(teamTemplateService.list(page, size));
    }

    @GetMapping("/{id}")
    public ApiResponse<TeamTemplateDetail> get(@PathVariable("id") long templateId) {
        return ApiResponse.ok(teamTemplateService.get(templateId));
    }

    @PutMapping("/{id}")
    public ApiResponse<TeamTemplateDetail> update(
            @PathVariable("id") long templateId,
            @Valid @RequestBody TeamTemplateUpdateRequest request) {
        return ApiResponse.ok(teamTemplateService.update(templateId, request));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<TeamTemplateDeleteData> delete(@PathVariable("id") long templateId) {
        return ApiResponse.ok(teamTemplateService.delete(templateId));
    }

    @PostMapping("/{id}/use")
    public ApiResponse<TeamTemplateUseData> use(@PathVariable("id") long templateId) {
        return ApiResponse.ok(teamTemplateService.use(templateId));
    }
}
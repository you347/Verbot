package com.verbot.team.dto.response;

/**
 * 模板软删除响应（WB-19，{@code DELETE /api/v1/team-templates/{id}}）。
 *
 * <p>只置 {@code is_deleted=1}，不做物理删除；owner-only，越权/不存在统一 404。</p>
 */
public class TeamTemplateDeleteData {

    private Long id;

    private Boolean deleted;

    public TeamTemplateDeleteData() {
    }

    public TeamTemplateDeleteData(Long id, Boolean deleted) {
        this.id = id;
        this.deleted = deleted;
    }

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Boolean getDeleted() {
        return deleted;
    }

    public void setDeleted(Boolean deleted) {
        this.deleted = deleted;
    }
}
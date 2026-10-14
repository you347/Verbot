package com.verbot.output.dto.response;

/**
 * 删除产出响应 data（契约 java-api.yaml outputDelete）：{@code id / is_deleted}。
 */
public class OutputDeleteData {

    private Long id;

    private Boolean isDeleted;

    public OutputDeleteData() {
    }

    public OutputDeleteData(Long id, Boolean isDeleted) {
        this.id = id;
        this.isDeleted = isDeleted;
    }

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Boolean getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Boolean isDeleted) {
        this.isDeleted = isDeleted;
    }
}

package com.verbot.output.dto.request;

import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * 更新产出文件请求体，对应 {@code contracts/openapi/java-api.yaml} outputUpdate（文档 9.4）。
 *
 * <p>可编辑字段：{@code file_name}（重命名记录）、{@code tags}（自定义标签数组）。
 * 两者均可选，仅更新显式传入的字段；{@code tags} 落库为 JSON 数组字符串。</p>
 */
public class OutputUpdateRequest {

    @Size(max = 200, message = "file_name 长度不能超过 200")
    private String fileName;

    private List<String> tags;

    public String getFileName() {
        return fileName;
    }

    public void setFileName(String fileName) {
        this.fileName = fileName;
    }

    public List<String> getTags() {
        return tags;
    }

    public void setTags(List<String> tags) {
        this.tags = tags;
    }
}

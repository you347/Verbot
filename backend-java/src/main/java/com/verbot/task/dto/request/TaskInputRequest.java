package com.verbot.task.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 用户输入回复请求体，对应 {@code java-api.yaml#TaskInputRequest}（文档 7.6）。
 */
public class TaskInputRequest {

    @NotBlank(message = "不能为空")
    private String content;

    @NotBlank(message = "不能为空")
    private String inputType;

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public String getInputType() {
        return inputType;
    }

    public void setInputType(String inputType) {
        this.inputType = inputType;
    }
}
package com.verbot.harness.dto;

/**
 * 人工重试响应（{@code JobRetryData}）；重复请求返回首次创建的新 Job。
 */
public record JobRetryData(
        JobPublic job,
        String retriedFrom,
        Integer retryDepth) {
}

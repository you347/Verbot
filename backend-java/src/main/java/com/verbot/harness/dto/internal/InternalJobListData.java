package com.verbot.harness.dto.internal;

import java.util.List;

/**
 * 内部列表（{@code InternalJobListData}；{@code GET /api/v1/internal/harness/jobs}）。
 */
public record InternalJobListData(List<InternalJob> jobs) {
}
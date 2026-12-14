package com.verbot.memory.service;

/**
 * 单条向量同步结果（CLC-R1 / R1-A，01 §4.3）。
 *
 * @param applied       目标状态是否已达成（含同版本幂等命中）
 * @param stale         入参版本低于 Python 本地 source_version（未覆盖高版本）
 * @param sourceVersion 处理后的 memory_vectors.source_version；无既有行且 delete 时为 0
 * @param chromaId      upsert 生效/幂等命中时的向量 ID；delete 或 stale 时为 null
 */
public record MemoryVectorSyncResult(
        boolean applied,
        boolean stale,
        int sourceVersion,
        String chromaId) {
}

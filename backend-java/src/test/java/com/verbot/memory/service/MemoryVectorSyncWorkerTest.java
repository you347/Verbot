package com.verbot.memory.service;

import com.verbot.memory.repository.GlobalMemoryAuthorityRepository;
import com.verbot.memory.repository.GlobalMemoryState;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 同步 worker（CLC-R1 / R1-A，01 §4.4）。
 *
 * <p>断言：以 {@code global_memories} 当前状态重新判定（陈旧 upsert 改发 delete）、
 * stale 视为成功、失败退避重试、超过上限进入死信。</p>
 */
@ExtendWith(MockitoExtension.class)
class MemoryVectorSyncWorkerTest {

    private static final long USER_ID = 7L;

    private static final long MEMORY_ID = 101L;

    private static final LocalDateTime NOW = LocalDateTime.of(2026, 12, 2, 10, 0);

    @Mock
    private MemoryVectorSyncOutbox outbox;

    @Mock
    private GlobalMemoryAuthorityRepository authorityRepository;

    @Mock
    private MemoryVectorSyncClient client;

    private MemoryVectorSyncWorker worker;

    @BeforeEach
    void setUp() {
        worker = new MemoryVectorSyncWorker(outbox, authorityRepository, client);
    }

    private static MemoryVectorSyncJob job(String action, int version, int attempts) {
        return new MemoryVectorSyncJob(1L, USER_ID, MEMORY_ID, action, version, attempts);
    }

    private static GlobalMemoryState state(String status, boolean deleted, int version,
                                           LocalDateTime validUntil) {
        return new GlobalMemoryState(MEMORY_ID, "preference", "当前正文", status, deleted, version, validUntil);
    }

    @Test
    @DisplayName("upsert：发送当前正文与当前版本（不做陈旧正文覆盖）")
    void upsertSendsCurrentContentAndVersion() {
        when(outbox.claimDue(anyInt())).thenReturn(List.of(job("upsert", 3, 1)));
        when(authorityRepository.findState(USER_ID, MEMORY_ID))
                .thenReturn(Optional.of(state("approved", false, 5, null)));
        when(authorityRepository.now()).thenReturn(NOW);
        when(client.sync(USER_ID, MEMORY_ID, "upsert", 5, "当前正文", "preference"))
                .thenReturn(new MemoryVectorSyncResult(true, false, 5, "global_memory:101"));

        worker.processBatch();

        verify(client).sync(USER_ID, MEMORY_ID, "upsert", 5, "当前正文", "preference");
        verify(outbox).markDone(1L);
    }

    @Test
    @DisplayName("upsert 但当前已不可见 → 改发 delete")
    void staleEntityIsSentAsDelete() {
        when(outbox.claimDue(anyInt())).thenReturn(List.of(job("upsert", 3, 1)));
        when(authorityRepository.findState(USER_ID, MEMORY_ID))
                .thenReturn(Optional.of(state("rejected", false, 4, null)));
        when(authorityRepository.now()).thenReturn(NOW);
        when(client.sync(USER_ID, MEMORY_ID, "delete", 4, null, null))
                .thenReturn(new MemoryVectorSyncResult(true, false, 4, null));

        worker.processBatch();

        verify(client).sync(USER_ID, MEMORY_ID, "delete", 4, null, null);
        verify(outbox).markDone(1L);
    }

    @Test
    @DisplayName("delete：记忆行已删时仍按当前版本发送删除")
    void deleteUsesCurrentVersion() {
        when(outbox.claimDue(anyInt())).thenReturn(List.of(job("delete", 3, 1)));
        when(authorityRepository.findState(USER_ID, MEMORY_ID))
                .thenReturn(Optional.of(state("approved", true, 6, null)));
        when(authorityRepository.now()).thenReturn(NOW);
        when(client.sync(USER_ID, MEMORY_ID, "delete", 6, null, null))
                .thenReturn(new MemoryVectorSyncResult(true, false, 6, null));

        worker.processBatch();

        verify(client).sync(USER_ID, MEMORY_ID, "delete", 6, null, null);
        verify(outbox).markDone(1L);
    }

    @Test
    @DisplayName("stale（Python 已有更高版本）视为成功，不重试")
    void staleIsTreatedAsDone() {
        when(outbox.claimDue(anyInt())).thenReturn(List.of(job("upsert", 3, 1)));
        when(authorityRepository.findState(USER_ID, MEMORY_ID))
                .thenReturn(Optional.of(state("approved", false, 3, null)));
        when(authorityRepository.now()).thenReturn(NOW);
        when(client.sync(USER_ID, MEMORY_ID, "upsert", 3, "当前正文", "preference"))
                .thenReturn(new MemoryVectorSyncResult(false, true, 7, null));

        worker.processBatch();

        verify(outbox).markDone(1L);
        verify(outbox, never()).scheduleRetry(anyLong(), any(), any());
    }

    @Test
    @DisplayName("失败：attempts<10 → 退避重试，error_code 不含正文")
    void retryableFailureSchedulesRetry() {
        when(outbox.claimDue(anyInt())).thenReturn(List.of(job("upsert", 3, 2)));
        when(authorityRepository.findState(USER_ID, MEMORY_ID))
                .thenReturn(Optional.of(state("approved", false, 3, null)));
        when(authorityRepository.now()).thenReturn(NOW);
        when(client.sync(USER_ID, MEMORY_ID, "upsert", 3, "当前正文", "preference"))
                .thenThrow(new MemoryVectorSyncException("http_500"));

        worker.processBatch();

        verify(outbox).scheduleRetry(1L, NOW.plusSeconds(8), "http_500");
        verify(outbox, never()).markDone(1L);
    }

    @Test
    @DisplayName("失败：attempts 达到 10 → 死信")
    void exhaustedFailureGoesDead() {
        when(outbox.claimDue(anyInt())).thenReturn(List.of(job("upsert", 3, 10)));
        when(authorityRepository.findState(USER_ID, MEMORY_ID))
                .thenReturn(Optional.of(state("approved", false, 3, null)));
        when(authorityRepository.now()).thenReturn(NOW);
        when(client.sync(USER_ID, MEMORY_ID, "upsert", 3, "当前正文", "preference"))
                .thenThrow(new MemoryVectorSyncException("timeout"));

        worker.processBatch();

        verify(outbox).markDead(1L, "timeout");
        verify(outbox, never()).scheduleRetry(eq(1L), any(), any());
    }
}

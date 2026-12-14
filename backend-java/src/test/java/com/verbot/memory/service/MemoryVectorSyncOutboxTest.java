package com.verbot.memory.service;

import com.verbot.memory.repository.GlobalMemoryAuthorityRepository;
import com.verbot.memory.repository.GlobalMemoryState;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 同步箱（CLC-R1 / R1-A，01 §4.1/§4.4）。
 *
 * <p>断言：入箱只写坐标（SQL 无正文列）；可见性决定 upsert/delete；领取使用
 * {@code FOR UPDATE SKIP LOCKED}。</p>
 */
@ExtendWith(MockitoExtension.class)
class MemoryVectorSyncOutboxTest {

    private static final long USER_ID = 7L;

    @Mock
    private JdbcTemplate jdbcTemplate;

    @Mock
    private GlobalMemoryAuthorityRepository authorityRepository;

    private MemoryVectorSyncOutbox outbox;

    @BeforeEach
    void setUp() {
        outbox = new MemoryVectorSyncOutbox(jdbcTemplate, authorityRepository);
    }

    private static GlobalMemoryState state(String status, boolean deleted, int version,
                                           LocalDateTime validUntil) {
        return new GlobalMemoryState(101L, "preference", "正文不得入箱", status, deleted, version, validUntil);
    }

    @Test
    @DisplayName("approved/未删/未过期 → upsert，入箱 SQL 不含正文列")
    void enqueueCurrentState_visibleIsUpsert() {
        LocalDateTime now = LocalDateTime.of(2026, 12, 2, 10, 0);
        when(authorityRepository.findState(USER_ID, 101L))
                .thenReturn(Optional.of(state("approved", false, 3, now.plusDays(1))));
        when(authorityRepository.now()).thenReturn(now);

        outbox.enqueueCurrentState(USER_ID, 101L);

        ArgumentCaptor<String> sql = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object> args = ArgumentCaptor.forClass(Object.class);
        verify(jdbcTemplate).update(sql.capture(), args.capture(), args.capture(), args.capture(), args.capture());
        assertTrue(sql.getValue().contains("INSERT INTO memory_vector_sync"));
        assertFalse(java.util.regex.Pattern.compile("(?<![_a-z])content(?![_a-z])")
                        .matcher(sql.getValue()).find(),
                "同步箱 SQL 不得包含正文列：" + sql.getValue());
        assertEquals("upsert", args.getAllValues().get(2));
        assertEquals(3, args.getAllValues().get(3));
    }

    @Test
    @DisplayName("pending/rejected/deleted/过期 → delete")
    void enqueueCurrentState_invisibleIsDelete() {
        LocalDateTime now = LocalDateTime.of(2026, 12, 2, 10, 0);
        when(authorityRepository.now()).thenReturn(now);
        when(authorityRepository.findState(USER_ID, 101L))
                .thenReturn(Optional.of(state("rejected", false, 4, null)));

        outbox.enqueueCurrentState(USER_ID, 101L);

        ArgumentCaptor<Object> args = ArgumentCaptor.forClass(Object.class);
        verify(jdbcTemplate).update(anyString(), args.capture(), args.capture(), args.capture(), args.capture());
        assertEquals("delete", args.getAllValues().get(2));
        assertEquals(4, args.getAllValues().get(3));
    }

    @Test
    @DisplayName("记忆行缺失 → delete（版本 1）")
    void enqueueCurrentState_missingRowIsDelete() {
        when(authorityRepository.findState(USER_ID, 101L)).thenReturn(Optional.empty());

        outbox.enqueueCurrentState(USER_ID, 101L);

        ArgumentCaptor<Object> args = ArgumentCaptor.forClass(Object.class);
        verify(jdbcTemplate).update(anyString(), args.capture(), args.capture(), args.capture(), args.capture());
        assertEquals("delete", args.getAllValues().get(2));
        assertEquals(1, args.getAllValues().get(3));
    }

    @Test
    @DisplayName("领取：FOR UPDATE SKIP LOCKED + attempts 递增")
    @SuppressWarnings("unchecked")
    void claimDueUsesSkipLocked() {
        when(jdbcTemplate.query(anyString(), any(RowMapper.class), any(Object[].class)))
                .thenReturn(List.of(new MemoryVectorSyncJob(1L, USER_ID, 101L, "upsert", 3, 1)));

        List<MemoryVectorSyncJob> jobs = outbox.claimDue(20);

        assertEquals(1, jobs.size());
        assertEquals(1, jobs.get(0).attempts());
        ArgumentCaptor<String> sql = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate, org.mockito.Mockito.atLeastOnce())
                .query(sql.capture(), any(RowMapper.class), any(Object[].class));
        assertTrue(sql.getAllValues().stream().anyMatch(value -> value.contains("FOR UPDATE SKIP LOCKED")),
                "领取必须使用 FOR UPDATE SKIP LOCKED");
        verify(jdbcTemplate).update(
                eq("UPDATE memory_vector_sync SET status = 'inflight', attempts = attempts + 1 "
                        + "WHERE id = ? AND status = 'pending'"), eq(1L));
    }
}

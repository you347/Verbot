package com.verbot.memory.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.memory.dto.response.MemoryReindexData;
import com.verbot.memory.mapper.AgentMemoryMapper;
import com.verbot.memory.repository.GlobalMemoryAuthorityRepository;
import com.verbot.memory.repository.GlobalMemoryState;

import cn.dev33.satoken.stp.StpUtil;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * {@link MemoryServiceImpl#reindexGlobal} 全量对账单元测试（CLC-R1 / R1-A，纯 Mockito）。
 *
 * <p>覆盖：分批扫描、approved→upsert、pending/rejected/deleted/过期→delete、版本取权威值、
 * 0 条不扫描不入箱、不再直接调用 Python。</p>
 */
@ExtendWith(MockitoExtension.class)
class MemoryServiceImplReindexTest {

    private static final long USER_ID = 1L;

    @Mock
    private GlobalMemoryMapper globalMemoryMapper;

    @Mock
    private AgentMemoryMapper agentMemoryMapper;

    @Mock
    private AgentMapper agentMapper;

    @Mock
    private PythonInternalClient pythonInternalClient;

    @Mock
    private MemoryVectorSyncOutbox vectorSyncOutbox;

    @Mock
    private GlobalMemoryAuthorityRepository authorityRepository;

    private MemoryServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeEach
    void setUp() {
        service = new MemoryServiceImpl(globalMemoryMapper, agentMemoryMapper, agentMapper,
                pythonInternalClient, vectorSyncOutbox, authorityRepository);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private static GlobalMemoryState state(long id, String status, boolean deleted,
                                           int version, LocalDateTime validUntil) {
        return new GlobalMemoryState(id, null, null, status, deleted, version, validUntil);
    }

    private static List<GlobalMemoryState> rows(long startId, int count, String status,
                                                boolean deleted, LocalDateTime validUntil) {
        List<GlobalMemoryState> rows = new ArrayList<>();
        for (int i = 0; i < count; i++) {
            rows.add(state(startId + i, status, deleted, 3, validUntil));
        }
        return rows;
    }

    @Test
    @DisplayName("250 条 → 2 批（200/50）；approved→upsert，其余→delete；版本取权威 version")
    void reindexGlobal_enqueuesCurrentState() {
        LocalDateTime now = LocalDateTime.of(2026, 12, 2, 10, 0);
        LocalDateTime future = now.plusDays(30);
        when(authorityRepository.countAll(USER_ID)).thenReturn(250L);
        when(authorityRepository.now()).thenReturn(now);
        when(authorityRepository.scanForReconcile(eq(USER_ID), eq(200), anyLong()))
                .thenReturn(rows(1, 200, "approved", false, future))
                .thenReturn(rows(201, 50, "pending", false, null));

        MemoryReindexData data = service.reindexGlobal();

        assertEquals(250, data.total());
        assertEquals(200, data.indexed(), "兼容别名 indexed = upsert");
        assertEquals(50, data.skipped(), "兼容别名 skipped = delete");
        assertEquals(250, data.enqueued(), "enqueued = upsert + delete");
        assertEquals(200, data.upsert());
        assertEquals(50, data.delete());
        verify(vectorSyncOutbox, Mockito.times(200))
                .enqueue(eq(USER_ID), anyLong(), eq("upsert"), eq(3));
        verify(vectorSyncOutbox, Mockito.times(50))
                .enqueue(eq(USER_ID), anyLong(), eq("delete"), eq(3));
        verifyNoInteractions(pythonInternalClient);
    }

    @Test
    @DisplayName("rejected / deleted / 过期 一律入箱 delete")
    void reindexGlobal_nonVisibleRowsBecomeDelete() {
        LocalDateTime now = LocalDateTime.of(2026, 12, 2, 10, 0);
        when(authorityRepository.countAll(USER_ID)).thenReturn(3L);
        when(authorityRepository.now()).thenReturn(now);
        when(authorityRepository.scanForReconcile(eq(USER_ID), anyInt(), anyLong()))
                .thenReturn(List.of(
                        state(1, "rejected", false, 2, null),
                        state(2, "approved", true, 4, null),
                        state(3, "approved", false, 5, now.minusSeconds(1))));

        MemoryReindexData data = service.reindexGlobal();

        assertEquals(3, data.total());
        assertEquals(0, data.indexed());
        assertEquals(3, data.skipped());
        assertEquals(3, data.enqueued());
        assertEquals(0, data.upsert());
        assertEquals(3, data.delete());
        verify(vectorSyncOutbox).enqueue(USER_ID, 1L, "delete", 2);
        verify(vectorSyncOutbox).enqueue(USER_ID, 2L, "delete", 4);
        verify(vectorSyncOutbox).enqueue(USER_ID, 3L, "delete", 5);
    }

    @Test
    @DisplayName("0 条 → 直接返回 0/0/0，不扫描不入箱")
    void reindexGlobal_noRows() {
        when(authorityRepository.countAll(USER_ID)).thenReturn(0L);

        MemoryReindexData data = service.reindexGlobal();

        assertEquals(0, data.total());
        assertEquals(0, data.indexed());
        assertEquals(0, data.skipped());
        assertEquals(0, data.enqueued());
        assertEquals(0, data.upsert());
        assertEquals(0, data.delete());
        verify(authorityRepository, never()).scanForReconcile(anyLong(), anyInt(), anyLong());
        verifyNoInteractions(vectorSyncOutbox);
    }
}

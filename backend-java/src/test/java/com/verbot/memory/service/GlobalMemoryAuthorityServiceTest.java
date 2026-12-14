package com.verbot.memory.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.memory.dto.response.CallbackGlobalMemoryResolveData;
import com.verbot.memory.repository.GlobalMemoryAuthorityRepository;
import com.verbot.memory.repository.VisibleGlobalMemory;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDateTime;
import java.util.List;
import java.util.stream.LongStream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 共享记忆权威回读服务（CLC-R1 / R1-A）。
 *
 * <p>可见性过滤由 repository SQL 保证（approved / 未删 / 未过期）；本测试覆盖：
 * 用户不存在 404、ID 去重升序、越界 400、正文只用 repository 返回值。</p>
 */
@ExtendWith(MockitoExtension.class)
class GlobalMemoryAuthorityServiceTest {

    private static final long USER_ID = 7L;

    @Mock
    private GlobalMemoryAuthorityRepository repository;

    private GlobalMemoryAuthorityService service;

    @BeforeEach
    void setUp() {
        service = new GlobalMemoryAuthorityService(repository);
    }

    @Test
    @DisplayName("正常：去重升序后回读，只返回 repository 给出的可见行")
    void resolve_returnsOnlyVisibleRows() {
        when(repository.userExists(USER_ID)).thenReturn(true);
        LocalDateTime validUntil = LocalDateTime.of(2027, 1, 1, 0, 0);
        when(repository.findVisible(eq(USER_ID), eq(List.of(101L, 102L))))
                .thenReturn(List.of(
                        new VisibleGlobalMemory(101, "preference", "MySQL 正文 101", 3, validUntil)));

        CallbackGlobalMemoryResolveData data = service.resolve(
                USER_ID, List.of(102L, 101L, 102L));

        assertEquals(1, data.items().size());
        assertEquals(101, data.items().get(0).memoryId());
        assertEquals("MySQL 正文 101", data.items().get(0).content());
        assertEquals(3, data.items().get(0).version());
        assertEquals(validUntil, data.items().get(0).validUntil());
        ArgumentCaptor<List<Long>> captor = ArgumentCaptor.forClass(List.class);
        verify(repository).findVisible(eq(USER_ID), captor.capture());
        assertEquals(List.of(101L, 102L), captor.getValue(), "ID 必须去重并升序");
    }

    @Test
    @DisplayName("用户不存在 → 404，且不查询任何记忆（不泄露存在性）")
    void resolve_unknownUserIs404() {
        when(repository.userExists(USER_ID)).thenReturn(false);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.resolve(USER_ID, List.of(1L)));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(repository, never()).findVisible(anyLong(), anyList());
    }

    @Test
    @DisplayName("超过 32 个 / 空 / 非正整数 → 40001")
    void resolve_invalidIdsAreRejected() {
        List<Long> tooMany = LongStream.rangeClosed(1, 33).boxed().toList();
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> service.resolve(USER_ID, tooMany)).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> service.resolve(USER_ID, List.of())).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> service.resolve(USER_ID, List.of(0L))).getCode());
    }
}

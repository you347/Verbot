package com.verbot.memory.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.memory.dto.response.CallbackGlobalMemorySearchData;
import com.verbot.memory.dto.response.CallbackGlobalMemorySearchItem;
import com.verbot.memory.repository.GlobalMemoryAuthorityRepository;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * LA-2 / LA-07 共享记忆 FULLTEXT 词面检索（服务层校验 + 透传）。
 */
@ExtendWith(MockitoExtension.class)
class GlobalMemoryFulltextSearchTest {

    private static final long USER_ID = 7L;

    @Mock
    private GlobalMemoryAuthorityRepository repository;

    private GlobalMemoryAuthorityService service;

    @BeforeEach
    void setUp() {
        service = new GlobalMemoryAuthorityService(repository);
    }

    @Test
    @DisplayName("正常：校验用户存在后返回可见命中（含权威正文/rank/score）")
    void search_returnsVisibleItems() {
        CallbackGlobalMemorySearchItem item = new CallbackGlobalMemorySearchItem(
                55L, "preference", "用户偏好美式咖啡", 2, null, 1, 3.5, 0.58, "high", true);
        when(repository.userExists(USER_ID)).thenReturn(true);
        when(repository.searchVisibleFulltext(eq(USER_ID), eq("美式咖啡"), eq(20)))
                .thenReturn(List.of(item));

        CallbackGlobalMemorySearchData data = service.searchFulltext(USER_ID, " 美式咖啡 ", 20);

        assertEquals(1, data.items().size());
        assertEquals(55L, data.items().get(0).memoryId());
        assertEquals("用户偏好美式咖啡", data.items().get(0).content());
        assertEquals(0.58, data.items().get(0).utilityScore());
        ArgumentCaptor<String> sql = ArgumentCaptor.forClass(String.class);
        verify(repository).searchVisibleFulltext(eq(USER_ID), sql.capture(), eq(20));
        assertEquals("美式咖啡", sql.getValue(), "query 必须 trim 后传入");
    }

    @Test
    @DisplayName("参数非法：空 q / top_k 越界 / user_id 非法 → 40001；用户不存在 → 404")
    void search_rejectsInvalidParams() {
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> service.searchFulltext(USER_ID, "   ", 20)).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> service.searchFulltext(USER_ID, "q", 0)).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> service.searchFulltext(USER_ID, "q", 21)).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> service.searchFulltext(0, "q", 20)).getCode());
        verify(repository, never()).searchVisibleFulltext(anyLong(), anyString(), anyInt());

        when(repository.userExists(USER_ID)).thenReturn(false);
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class, () -> service.searchFulltext(USER_ID, "q", 20)).getCode());
    }
}

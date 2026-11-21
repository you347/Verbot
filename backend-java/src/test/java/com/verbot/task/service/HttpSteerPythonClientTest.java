package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;

/**
 * SE-7B / V-10：{@link HttpSteerPythonClient} 的上游状态 → 冻结业务码映射单测。
 *
 * <p>映射只在 Python 非 200 时触发：409 → 40901（状态冲突，复用既有码族）、404 → 40401、
 * 400 → 40001、其余 → 50001。不扩展码表、不静默、不伪造成功。</p>
 */
class HttpSteerPythonClientTest {

    @Test
    @DisplayName("上游 HTTP 状态映射既有业务码族（409/404/400/其余）")
    void mapUpstreamError() {
        int[][] cases = {
                {409, 40901},
                {404, 40401},
                {400, 40001},
                {500, 50001},
                {502, 50001},
                {429, 50001},
        };
        for (int[] item : cases) {
            BusinessException ex = HttpSteerPythonClient.mapUpstreamError(item[0]);
            assertEquals(item[1], ex.getCode(), "HTTP " + item[0]);
        }
    }

    @Test
    @DisplayName("映射不改动既有码表（40901 仍是 ACCOUNT_EXISTS 的码值）")
    void mapUpstreamError_reusesFrozenCodes() {
        assertEquals(40901, ResultCode.ACCOUNT_EXISTS.getCode());
        assertEquals(40401, ResultCode.NOT_FOUND.getCode());
        assertEquals(40001, ResultCode.PARAM_INVALID.getCode());
        assertEquals(50001, ResultCode.INTERNAL_ERROR.getCode());
    }
}
package com.verbot.tool.cache.controller;

import com.verbot.tool.cache.ToolCacheMetricsRecorder;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.validation.beanvalidation.LocalValidatorFactoryBean;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * H4-01：指标上报接口（standalone MockMvc，不启动 Spring 上下文）。
 *
 * <p>只验证三件事：正常上报累加、负值/超上限拒绝（400）、缺字段拒绝（400）。
 * 鉴权由 {@code InternalKeyInterceptor} 统一负责（/api/v1/internal/**），本测试不重复验证。</p>
 */
class ToolCacheMetricsControllerTest {

    private ToolCacheMetricsRecorder recorder;

    private MockMvc mvc;

    @BeforeEach
    void setUp() {
        recorder = new ToolCacheMetricsRecorder(new SimpleMeterRegistry());
        mvc = MockMvcBuilders
                .standaloneSetup(new InternalToolCacheMetricsController(recorder))
                .setValidator(new LocalValidatorFactoryBean())
                .build();
    }

    @Test
    @DisplayName("正常上报：返回 200，三项计数按增量累加")
    void report_incrementsCounters() throws Exception {
        mvc.perform(post("/api/v1/internal/tool-cache/metrics")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"hits\":7,\"misses\":2,\"bypasses\":1}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200));

        assertEquals(7.0, recorder.count(ToolCacheMetricsRecorder.RESULT_HIT), 1e-9);
        assertEquals(2.0, recorder.count(ToolCacheMetricsRecorder.RESULT_MISS), 1e-9);
        assertEquals(1.0, recorder.count(ToolCacheMetricsRecorder.RESULT_BYPASS), 1e-9);
    }

    @Test
    @DisplayName("非法上报：负数 → 400，计数不变")
    void report_rejectsNegative() throws Exception {
        mvc.perform(post("/api/v1/internal/tool-cache/metrics")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"hits\":-1,\"misses\":2,\"bypasses\":1}"))
                .andExpect(status().isBadRequest());

        assertEquals(0.0, recorder.count(ToolCacheMetricsRecorder.RESULT_HIT), 1e-9);
    }

    @Test
    @DisplayName("非法上报：超过单批上限 → 400")
    void report_rejectsTooLarge() throws Exception {
        mvc.perform(post("/api/v1/internal/tool-cache/metrics")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"hits\":100001,\"misses\":0,\"bypasses\":0}"))
                .andExpect(status().isBadRequest());
    }

    @Test
    @DisplayName("非法上报：缺字段 → 400")
    void report_rejectsMissingField() throws Exception {
        mvc.perform(post("/api/v1/internal/tool-cache/metrics")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"hits\":1}"))
                .andExpect(status().isBadRequest());
    }
}

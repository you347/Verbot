package com.verbot.output.controller;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.output.dto.response.OutputPreviewData;
import com.verbot.output.dto.response.OutputPreviewData.DocxBlock;
import com.verbot.output.dto.response.OutputPreviewData.DocxPreview;
import com.verbot.output.dto.response.OutputPreviewData.Limits;
import com.verbot.output.service.OutputService;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.converter.json.JacksonJsonHttpMessageConverter;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.util.List;

import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link OutputController#preview} 路由测试（D1-3，standalone MockMvc）。
 *
 * <p>钉住 snake_case 契约字段：{@code from_snapshot / size_bytes / limits.max_blocks /
 * docx.blocks[].type}。</p>
 */
@ExtendWith(MockitoExtension.class)
class OutputControllerPreviewTest {

    @Mock
    private OutputService outputService;

    private MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        JsonMapper jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        this.mockMvc = MockMvcBuilders
                .standaloneSetup(new OutputController(outputService))
                .setControllerAdvice(new GlobalExceptionHandler())
                .setMessageConverters(new JacksonJsonHttpMessageConverter(jsonMapper))
                .build();
    }

    @Test
    @DisplayName("GET preview：200 + snake_case 结构化字段")
    void preview_returnsStructuredData() throws Exception {
        OutputPreviewData data = new OutputPreviewData(
                7L,
                "报告.docx",
                "word",
                "docx",
                "snapshot",
                true,
                2048L,
                false,
                new Limits(300, 50, 20, 10, 200, 26, 500),
                new DocxPreview(List.of(
                        new DocxBlock("paragraph", "标题", "Heading1", null),
                        new DocxBlock("table", null, null,
                                List.of(List.of("A1", "B1")))), false),
                null);
        when(outputService.preview(7L)).thenReturn(data);

        mockMvc.perform(get("/api/v1/outputs/7/preview"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.id").value(7))
                .andExpect(jsonPath("$.data.kind").value("docx"))
                .andExpect(jsonPath("$.data.source").value("snapshot"))
                .andExpect(jsonPath("$.data.from_snapshot").value(true))
                .andExpect(jsonPath("$.data.size_bytes").value(2048))
                .andExpect(jsonPath("$.data.truncated").value(false))
                .andExpect(jsonPath("$.data.limits.max_blocks").value(300))
                .andExpect(jsonPath("$.data.docx.blocks[0].type").value("paragraph"))
                .andExpect(jsonPath("$.data.docx.blocks[0].style").value("Heading1"))
                .andExpect(jsonPath("$.data.docx.blocks[1].rows[0][1]").value("B1"));
    }

    @Test
    @DisplayName("GET preview：越权/不存在 → 404 + 40401 统一错误体")
    void preview_notFoundIs404() throws Exception {
        when(outputService.preview(9L))
                .thenThrow(new BusinessException(ResultCode.NOT_FOUND, "产出文件不存在"));

        mockMvc.perform(get("/api/v1/outputs/9/preview"))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(40401));
    }
}
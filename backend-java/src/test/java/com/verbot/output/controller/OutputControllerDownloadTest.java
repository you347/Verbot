package com.verbot.output.controller;

import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.output.dto.response.OutputDownload;
import com.verbot.output.service.OutputService;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.converter.ResourceHttpMessageConverter;
import org.springframework.http.converter.json.JacksonJsonHttpMessageConverter;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link OutputController#download} 路由测试（W3-A，standalone MockMvc）。
 */
@ExtendWith(MockitoExtension.class)
class OutputControllerDownloadTest {

    @Mock
    private OutputService outputService;

    private MockMvc mockMvc;

    @TempDir
    Path tempDir;

    @BeforeEach
    void setUp() {
        JsonMapper jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        this.mockMvc = MockMvcBuilders
                .standaloneSetup(new OutputController(outputService))
                .setControllerAdvice(new GlobalExceptionHandler())
                .setMessageConverters(
                        new JacksonJsonHttpMessageConverter(jsonMapper),
                        new ResourceHttpMessageConverter())
                .build();
    }

    @Test
    @DisplayName("GET download：200 二进制字节 + 附件头 + nosniff + no-store")
    void download_returnsBinaryWithHeaders() throws Exception {
        Path file = tempDir.resolve("报告.md");
        Files.writeString(file, "# hello");
        when(outputService.prepareDownload(7L)).thenReturn(
                new OutputDownload(file, "报告.md", "text/markdown", 7L, true));

        mockMvc.perform(get("/api/v1/outputs/7/download"))
                .andExpect(status().isOk())
                .andExpect(content().contentType("text/markdown"))
                .andExpect(content().bytes("# hello".getBytes()))
                .andExpect(header().string("Content-Disposition",
                        org.hamcrest.Matchers.containsString("attachment")))
                .andExpect(header().string("X-Content-Type-Options", "nosniff"))
                .andExpect(header().string("Cache-Control", "private, no-store"));
    }
}

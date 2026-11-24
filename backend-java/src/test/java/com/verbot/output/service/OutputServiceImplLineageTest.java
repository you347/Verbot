package com.verbot.output.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.PageResult;
import com.verbot.output.dto.response.OutputDetail;
import com.verbot.output.dto.response.OutputListItem;

import cn.dev33.satoken.stp.StpUtil;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;

/**
 * 产出 lineage（D1-2）映射单元测试（纯 Mockito）。
 *
 * <p>钉住：outputs 三字段（run_id/step_order/source_tool）在列表/详情 DTO 的映射；
 * 旧行三列为 NULL 时 DTO 也返回 null（前端显示「—」，不伪造来源）。</p>
 */
@ExtendWith(MockitoExtension.class)
class OutputServiceImplLineageTest {

    private static final long USER_ID = 1L;

    private static final long OUTPUT_ID = 7L;

    private static final String RUN_ID = "11111111-2222-3333-4444-555555555555";

    @Mock
    private OutputMapper outputMapper;

    @Mock
    private OutputSnapshotStore snapshotStore;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private OutputServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Output.class);
    }

    @BeforeEach
    void setUp() {
        service = new OutputServiceImpl(outputMapper, objectMapper, snapshotStore);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private static Output output(Long id, boolean withLineage) {
        Output output = new Output();
        output.setId(id);
        output.setUserId(USER_ID);
        output.setAgentId(5L);
        output.setTaskId(50L);
        output.setFileName("report.docx");
        output.setFileType("word");
        output.setFilePath("/data/report.docx");
        output.setFileSize(4096L);
        output.setIsDeleted(false);
        output.setCreatedAt(LocalDateTime.now());
        output.setUpdatedAt(LocalDateTime.now());
        if (withLineage) {
            output.setRunId(RUN_ID);
            output.setStepOrder(3);
            output.setSourceTool("office_docx_write");
        }
        return output;
    }

    @Test
    @DisplayName("列表（D1-2）：lineage 三字段映射；旧行三列为 null（前端「—」）")
    void list_mapsLineageAndLegacyNulls() {
        when(outputMapper.selectCount(any())).thenReturn(2L);
        when(outputMapper.selectList(any())).thenReturn(List.of(
                output(OUTPUT_ID, true),
                output(OUTPUT_ID + 1, false)));

        PageResult<OutputListItem> page = service.list(1, 20, null, null);

        assertEquals(2L, page.getTotal());
        OutputListItem withLineage = page.getRecords().get(0);
        assertEquals(RUN_ID, withLineage.getRunId());
        assertEquals(3, withLineage.getStepOrder());
        assertEquals("office_docx_write", withLineage.getSourceTool());
        OutputListItem legacy = page.getRecords().get(1);
        assertNull(legacy.getRunId());
        assertNull(legacy.getStepOrder());
        assertNull(legacy.getSourceTool());
    }

    @Test
    @DisplayName("详情（D1-2）：lineage 三字段映射；旧行为 null")
    void detail_mapsLineageAndLegacyNulls() {
        when(outputMapper.selectOne(any())).thenReturn(output(OUTPUT_ID, true));
        OutputDetail detail = service.getDetail(OUTPUT_ID);
        assertEquals(RUN_ID, detail.getRunId());
        assertEquals(3, detail.getStepOrder());
        assertEquals("office_docx_write", detail.getSourceTool());

        when(outputMapper.selectOne(any())).thenReturn(output(OUTPUT_ID, false));
        OutputDetail legacy = service.getDetail(OUTPUT_ID);
        assertNull(legacy.getRunId());
        assertNull(legacy.getStepOrder());
        assertNull(legacy.getSourceTool());
    }
}
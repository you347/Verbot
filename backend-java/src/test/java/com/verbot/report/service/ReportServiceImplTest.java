package com.verbot.report.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.entity.WorkReport;
import com.verbot.callback.mapper.WorkReportMapper;
import com.verbot.common.api.PageResult;
import com.verbot.report.dto.response.WorkReportItem;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link ReportServiceImpl} 单元测试（M1-F，纯 Mockito，不连 MySQL）。
 *
 * <p>覆盖：分页字段映射（JSON 列→object）、用户隔离边界（无 Agent 直接空页）。</p>
 */
@ExtendWith(MockitoExtension.class)
class ReportServiceImplTest {

    @Mock
    private WorkReportMapper workReportMapper;
    @Mock
    private AgentMapper agentMapper;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private ReportServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, WorkReport.class);
    }

    @BeforeEach
    void setUp() {
        service = new ReportServiceImpl(workReportMapper, agentMapper, objectMapper);
    }

    private Agent ownedAgent(long id) {
        Agent agent = new Agent();
        agent.setId(id);
        agent.setUserId(1L);
        agent.setIsDeleted(false);
        return agent;
    }

    private WorkReport report(long id, long agentId) {
        WorkReport report = new WorkReport();
        report.setId(id);
        report.setAgentId(agentId);
        report.setTaskId(50L);
        report.setStatus("done");
        report.setSummary("完成");
        report.setDeliverables("[{\"name\":\"r.md\"}]");
        report.setConclusions("[{\"text\":\"结论\",\"source\":\"doc\"}]");
        report.setEvidence("[{\"source\":\"doc\"}]");
        report.setOpenIssues("[]");
        report.setBlockers("无");
        report.setFollowUps("跟进");
        report.setCreatedAt(LocalDateTime.now());
        report.setUpdatedAt(LocalDateTime.now());
        return report;
    }

    @Test
    @DisplayName("列表：JSON 列解析为对象，保留来源字段")
    void list_mapsJsonColumns() {
        when(agentMapper.selectList(any())).thenReturn(List.of(ownedAgent(5L)));
        when(workReportMapper.selectCount(any())).thenReturn(1L);
        when(workReportMapper.selectList(any())).thenReturn(List.of(report(1L, 5L)));

        PageResult<WorkReportItem> result =
                service.list(1L, null, null, null, null, 1, 20);

        assertEquals(1L, result.getTotal());
        assertEquals(1, result.getRecords().size());
        WorkReportItem item = result.getRecords().get(0);
        assertEquals(1L, item.getId());
        assertEquals(5L, item.getAgentId());
        assertEquals("done", item.getStatus());
        assertTrue(item.getDeliverables() instanceof List);
        assertTrue(item.getConclusions() instanceof List);
        Map<?, ?> conclusion = (Map<?, ?>) ((List<?>) item.getConclusions()).get(0);
        assertEquals("doc", conclusion.get("source"));
    }

    @Test
    @DisplayName("隔离：当前用户无 Agent -> 直接空页且不查报告表")
    void list_noOwnedAgents_returnsEmpty() {
        when(agentMapper.selectList(any())).thenReturn(List.of());

        PageResult<WorkReportItem> result =
                service.list(1L, null, null, null, null, 1, 20);

        assertEquals(0L, result.getTotal());
        assertTrue(result.getRecords().isEmpty());
        verify(workReportMapper, never()).selectCount(any());
        verify(workReportMapper, never()).selectList(any());
    }
}
package com.verbot.learning.service;

import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.CallbackMemoryRelationItem;
import com.verbot.learning.dto.CallbackMemoryRelationSeed;
import com.verbot.learning.dto.CallbackMemoryRelationsExpandRequest;
import com.verbot.learning.dto.CallbackMemoryRelationsRequest;
import com.verbot.learning.dto.MemoryRelationsData;
import com.verbot.learning.dto.MemoryRelationsExpandData;
import com.verbot.learning.repository.MemoryRelationRepository;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.test.util.ReflectionTestUtils;

import java.math.BigDecimal;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class LearningMemoryRelationServiceTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private MemoryRelationRepository repository;

    private LearningMemoryRelationService service;

    @BeforeEach
    void setUp() {
        service = new LearningMemoryRelationService(taskMapper, repository);
        ReflectionTestUtils.setField(service, "relationsEnabled", true);
        ReflectionTestUtils.setField(service, "maxTopK", 20);
    }

    private static Task task(long id, long userId, long agentId) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setAgentId(agentId);
        task.setIsDeleted(0);
        return task;
    }

    private static CallbackMemoryRelationItem item(String subject, String type, long sourceId) {
        CallbackMemoryRelationItem item = new CallbackMemoryRelationItem();
        item.setSubject(subject);
        item.setRelation("依赖");
        item.setObject("源文件");
        item.setSourceMemoryType(type);
        item.setSourceMemoryId(sourceId);
        item.setConfidence(0.8);
        return item;
    }

    private static CallbackMemoryRelationsRequest request(CallbackMemoryRelationItem... items) {
        CallbackMemoryRelationsRequest request = new CallbackMemoryRelationsRequest();
        request.setTaskId(10L);
        request.setRunId("run-1");
        request.setUserId(7L);
        request.setAgentId(3L);
        request.setRelations(List.of(items));
        return request;
    }

    @Test
    @DisplayName("默认关闭：handleRelations/expand 返回 disabled 且零 DB 访问")
    void disabled_by_default() {
        ReflectionTestUtils.setField(service, "relationsEnabled", false);

        MemoryRelationsData data = service.handleRelations(request(item("周报流程", "agent_memory", 11L)));
        assertTrue(data.isDisabled());
        assertEquals(0, data.getApplied());
        assertEquals("relations_disabled", data.getReason());

        CallbackMemoryRelationsExpandRequest expand = new CallbackMemoryRelationsExpandRequest();
        expand.setUserId(7L);
        expand.setAgentId(3L);
        expand.setSeeds(List.of(seed("agent_memory", 11L)));
        MemoryRelationsExpandData expanded = service.expand(expand);
        assertTrue(expanded.isDisabled());
        assertTrue(expanded.getCandidates().isEmpty());
        verifyNoInteractions(taskMapper, repository);
    }

    @Test
    @DisplayName("开启：校验来源可见性，幂等重复计入 skipped，非法条目跳过")
    void handle_relations_validates_and_inserts() {
        when(taskMapper.selectById(10L)).thenReturn(task(10L, 7L, 3L));
        when(repository.existsAgentMemory(7L, 3L, 11L)).thenReturn(true);
        when(repository.existsGlobalMemory(7L, 55L)).thenReturn(false);
        when(repository.insertIgnore(eq(7L), eq(3L), eq("周报流程"), eq("依赖"), eq("源文件"),
                eq("agent_memory"), eq(11L), eq(new BigDecimal("0.800")))).thenReturn(1);
        when(repository.insertIgnore(eq(7L), eq(3L), eq("重复"), eq("依赖"), eq("源文件"),
                eq("agent_memory"), eq(11L), eq(new BigDecimal("0.800")))).thenReturn(0);

        // 第 3 条来源不可见 → 跳过；第 4 条 confidence 非法 → 跳过
        CallbackMemoryRelationItem invisible = item("共享", "global_memory", 55L);
        CallbackMemoryRelationItem badConfidence = item("坏置信度", "agent_memory", 12L);
        badConfidence.setConfidence(1.5);

        MemoryRelationsData data = service.handleRelations(request(
                item("周报流程", "agent_memory", 11L),
                item("重复", "agent_memory", 11L),
                invisible,
                badConfidence));

        assertFalse(data.isDisabled());
        assertEquals(1, data.getApplied());
        assertEquals(3, data.getSkipped());
        assertEquals("ok", data.getReason());
        verify(repository).insertIgnore(eq(7L), eq(3L), eq("周报流程"), eq("依赖"), eq("源文件"),
                eq("agent_memory"), eq(11L), any(BigDecimal.class));
        verify(repository, never()).insertIgnore(eq(7L), eq(3L), eq("共享"), any(), any(),
                any(), anyLong(), any());
    }

    @Test
    @DisplayName("开启：任务归属不符抛 FORBIDDEN；超过 10 条抛 PARAM_INVALID")
    void handle_relations_rejects_foreign_task_and_overflow() {
        when(taskMapper.selectById(10L)).thenReturn(task(10L, 999L, 3L));
        assertThrows(BusinessException.class,
                () -> service.handleRelations(request(item("周报流程", "agent_memory", 11L))));

        CallbackMemoryRelationItem[] many = new CallbackMemoryRelationItem[11];
        for (int i = 0; i < many.length; i++) {
            many[i] = item("实体" + i, "agent_memory", 11L);
        }
        assertThrows(BusinessException.class, () -> service.handleRelations(request(many)));
    }

    @Test
    @DisplayName("expand：种子关系实体做 1 跳 LOCATE 匹配并按实体权重评分、排除种子自身")
    void expand_scores_candidates_and_excludes_seed() {
        when(repository.findSeedRelations(eq(7L), eq(3L), any())).thenReturn(List.of(
                new MemoryRelationRepository.SourceRelationRow(
                        "周报流程", "依赖", "源文件", "agent_memory", 11L, new BigDecimal("0.800"))));
        when(repository.findAgentMemoriesContaining(eq(7L), eq(3L), anyList(), any()))
                .thenReturn(List.of(
                        new MemoryRelationRepository.MemoryContentRow(21L, "周报流程需要读取源文件后汇总"),
                        new MemoryRelationRepository.MemoryContentRow(22L, "仅提到周报流程"),
                        new MemoryRelationRepository.MemoryContentRow(23L, "无关内容")));

        CallbackMemoryRelationsExpandRequest request = new CallbackMemoryRelationsExpandRequest();
        request.setUserId(7L);
        request.setAgentId(3L);
        request.setSeeds(List.of(seed("agent_memory", 11L)));
        request.setMemoryTypeFilter("agent_memory");
        request.setTopK(5);

        MemoryRelationsExpandData data = service.expand(request);

        assertFalse(data.isDisabled());
        assertEquals("ok", data.getReason());
        assertEquals(2, data.getCandidates().size());
        assertEquals(21L, data.getCandidates().get(0).getMemoryId());
        assertEquals(1.6, data.getCandidates().get(0).getScore(), 0.0001);
        assertEquals(22L, data.getCandidates().get(1).getMemoryId());
        assertEquals(0.8, data.getCandidates().get(1).getScore(), 0.0001);
        verify(repository).findAgentMemoriesContaining(eq(7L), eq(3L), anyList(), any());
        verify(repository, never()).findGlobalMemoriesContaining(anyLong(), anyList(), any());
    }

    private static CallbackMemoryRelationSeed seed(String type, long id) {
        CallbackMemoryRelationSeed seed = new CallbackMemoryRelationSeed();
        seed.setMemoryType(type);
        seed.setMemoryId(id);
        return seed;
    }
}

package com.verbot.output.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.output.dto.request.OutputUpdateRequest;
import com.verbot.output.dto.response.OutputDeleteData;
import com.verbot.output.dto.response.OutputDetail;
import com.verbot.output.dto.response.OutputListItem;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import tools.jackson.databind.ObjectMapper;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.util.List;

/**
 * 产出服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：一切查询/更新强制带 {@code user_id}；越权访问一律 40401；</li>
 *   <li>软删除：仅置 {@code is_deleted=1}，磁盘文件不动（ADR D16 产出落盘于 {@code output/}）；</li>
 *   <li>{@code tags} 在库中为 JSON 数组字符串，进出双向转换；解析失败降级为 {@code null}（不伪造）；</li>
 *   <li>列表默认排除已软删记录，按 {@code created_at} 倒序；分页手工 {@code LIMIT/OFFSET}。</li>
 * </ul>
 */
@Service
public class OutputServiceImpl implements OutputService {

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 100;

    private final OutputMapper outputMapper;

    private final ObjectMapper objectMapper;

    public OutputServiceImpl(OutputMapper outputMapper, ObjectMapper objectMapper) {
        this.outputMapper = outputMapper;
        this.objectMapper = objectMapper;
    }

    @Override
    public PageResult<OutputListItem> list(int page, int size, Long agentId, String fileType) {
        long userId = requireLoginUserId();
        int p = page < 1 ? 1 : page;
        int s = size < 1 ? DEFAULT_PAGE_SIZE : Math.min(size, MAX_PAGE_SIZE);

        LambdaQueryWrapper<Output> wrapper = Wrappers.<Output>lambdaQuery()
                .eq(Output::getUserId, userId)
                .eq(Output::getIsDeleted, false);
        if (agentId != null) {
            wrapper.eq(Output::getAgentId, agentId);
        }
        if (StringUtils.hasText(fileType)) {
            wrapper.eq(Output::getFileType, fileType);
        }
        long total = outputMapper.selectCount(wrapper);
        wrapper.orderByDesc(Output::getCreatedAt).orderByDesc(Output::getId);
        List<OutputListItem> records = outputMapper
                .selectList(wrapper.last("LIMIT " + s + " OFFSET " + (long) (p - 1) * s))
                .stream().map(this::toListItem).toList();
        return PageResult.of(records, total, p, s);
    }

    @Override
    public OutputDetail getDetail(long outputId) {
        return toDetail(findOwnedOutput(requireLoginUserId(), outputId));
    }

    @Override
    @Transactional
    public OutputDetail update(long outputId, OutputUpdateRequest request) {
        long userId = requireLoginUserId();
        findOwnedOutput(userId, outputId);

        Output update = new Output();
        update.setId(outputId);
        boolean changed = false;
        if (request.getFileName() != null) {
            update.setFileName(request.getFileName().trim());
            changed = true;
        }
        if (request.getTags() != null) {
            update.setTags(serializeTags(request.getTags()));
            changed = true;
        }
        if (changed) {
            outputMapper.updateById(update);
        }
        return toDetail(findOwnedOutput(userId, outputId));
    }

    @Override
    @Transactional
    public OutputDeleteData delete(long outputId) {
        long userId = requireLoginUserId();
        findOwnedOutput(userId, outputId);
        outputMapper.update(null, Wrappers.<Output>lambdaUpdate()
                .eq(Output::getId, outputId)
                .eq(Output::getUserId, userId)
                .set(Output::getIsDeleted, true));
        return new OutputDeleteData(outputId, Boolean.TRUE);
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    private Output findOwnedOutput(long userId, long outputId) {
        Output output = outputMapper.selectOne(Wrappers.<Output>lambdaQuery()
                .eq(Output::getId, outputId)
                .eq(Output::getUserId, userId)
                .eq(Output::getIsDeleted, false)
                .last("LIMIT 1"));
        if (output == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "产出文件不存在");
        }
        return output;
    }

    private OutputListItem toListItem(Output output) {
        OutputListItem item = new OutputListItem();
        item.setId(output.getId());
        item.setAgentId(output.getAgentId());
        item.setTaskId(output.getTaskId());
        item.setFileName(output.getFileName());
        item.setFileType(output.getFileType());
        item.setFilePath(output.getFilePath());
        item.setFileSize(output.getFileSize());
        item.setTags(parseTags(output.getTags()));
        item.setIsDeleted(output.getIsDeleted());
        item.setCreatedAt(output.getCreatedAt());
        return item;
    }

    private OutputDetail toDetail(Output output) {
        OutputDetail detail = new OutputDetail();
        detail.setId(output.getId());
        detail.setUserId(output.getUserId());
        detail.setAgentId(output.getAgentId());
        detail.setTaskId(output.getTaskId());
        detail.setFileName(output.getFileName());
        detail.setFileType(output.getFileType());
        detail.setFilePath(output.getFilePath());
        detail.setFileSize(output.getFileSize());
        detail.setCloudUrl(output.getCloudUrl());
        detail.setIsCloudSynced(output.getIsCloudSynced());
        detail.setTags(parseTags(output.getTags()));
        detail.setCreatedAt(output.getCreatedAt());
        detail.setUpdatedAt(output.getUpdatedAt());
        return detail;
    }

    /** 解析 tags JSON 数组字符串；空值或解析失败返回 {@code null}（不伪造）。 */
    private List<String> parseTags(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            String[] array = objectMapper.readValue(json, String[].class);
            return List.of(array);
        } catch (RuntimeException e) {
            return null;
        }
    }

    /** 序列化 tags 数组为 JSON 字符串。 */
    private String serializeTags(List<String> tags) {
        try {
            return objectMapper.writeValueAsString(tags);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "产出标签序列化失败");
        }
    }
}

package com.verbot.spec.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.spec.dto.SpecCreateRequest;
import com.verbot.spec.dto.SpecDocumentItem;
import com.verbot.spec.dto.SpecUpdateRequest;
import com.verbot.spec.entity.SpecDocument;
import com.verbot.spec.mapper.SpecDocumentMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 规格文档实现。
 *
 * <p>设计要点：</p>
 * <ul>
 *   <li>规格文档严格按用户隔离：查询/更新/删除都带 {@code user_id} 条件，
 *       别人的文档一律当「不存在」处理（404 而不是 403，不泄漏资源是否存在）；</li>
 *   <li>更新是部分更新：null = 不修改，空字符串 = 主动清空该段；</li>
 *   <li>标题去空白后必须非空且 ≤200 字符（列宽），三段正文单段 ≤200000 字符
 *       （MEDIUMTEXT 上限 16MB，这里限制的是「人写不完的量」，防误粘贴整库日志）；</li>
 *   <li>时间戳由应用写入：与项目其它表一致，不依赖数据库默认值，便于单测断言。</li>
 * </ul>
 */
@Service
public class SpecServiceImpl implements SpecService {

    /** spec_documents.title 为 VARCHAR(200)：按字符截断，去空白后计数。 */
    static final int MAX_TITLE_CHARS = 200;

    /** 单段正文上限（字符），超出按参数非法拒绝，不静默截断。 */
    static final int MAX_PARAGRAPH_CHARS = 200_000;

    private final SpecDocumentMapper specMapper;

    public SpecServiceImpl(SpecDocumentMapper specMapper) {
        this.specMapper = specMapper;
    }

    @Override
    public List<SpecDocumentItem> list() {
        long userId = requireLoginUserId();
        return specMapper.selectList(Wrappers.<SpecDocument>lambdaQuery()
                        .eq(SpecDocument::getUserId, userId)
                        .orderByDesc(SpecDocument::getUpdatedAt))
                .stream().map(this::toItem).toList();
    }

    @Override
    @Transactional
    public SpecDocumentItem create(SpecCreateRequest request) {
        long userId = requireLoginUserId();
        String title = normalizeTitle(request.title());
        requireParagraphLength("需求", request.requirement());
        requireParagraphLength("设计", request.design());
        requireParagraphLength("任务", request.tasks());

        LocalDateTime now = LocalDateTime.now();
        SpecDocument doc = new SpecDocument();
        doc.setUserId(userId);
        doc.setTitle(title);
        doc.setRequirement(request.requirement());
        doc.setDesign(request.design());
        doc.setTasks(request.tasks());
        doc.setCreatedAt(now);
        doc.setUpdatedAt(now);
        specMapper.insert(doc);
        return toItem(doc);
    }

    @Override
    public SpecDocumentItem get(long id) {
        long userId = requireLoginUserId();
        return toItem(findOwned(id, userId));
    }

    @Override
    @Transactional
    public SpecDocumentItem update(long id, SpecUpdateRequest request) {
        long userId = requireLoginUserId();
        SpecDocument doc = findOwned(id, userId);

        if (request.title() != null) {
            doc.setTitle(normalizeTitle(request.title()));
        }
        if (request.requirement() != null) {
            requireParagraphLength("需求", request.requirement());
            doc.setRequirement(request.requirement());
        }
        if (request.design() != null) {
            requireParagraphLength("设计", request.design());
            doc.setDesign(request.design());
        }
        if (request.tasks() != null) {
            requireParagraphLength("任务", request.tasks());
            doc.setTasks(request.tasks());
        }
        doc.setUpdatedAt(LocalDateTime.now());
        specMapper.updateById(doc);
        return toItem(doc);
    }

    @Override
    @Transactional
    public void delete(long id) {
        long userId = requireLoginUserId();
        findOwned(id, userId);
        specMapper.deleteById(id);
    }

    // ---------------------------------------------------------------------
    // 内部
    // ---------------------------------------------------------------------

    private SpecDocument findOwned(long id, long userId) {
        SpecDocument doc = specMapper.selectOne(Wrappers.<SpecDocument>lambdaQuery()
                .eq(SpecDocument::getId, id)
                .eq(SpecDocument::getUserId, userId)
                .last("LIMIT 1"));
        if (doc == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "规格文档不存在");
        }
        return doc;
    }

    /** 标题去空白后必须 1-200 字符；超长或空白都按参数非法拒绝。 */
    private String normalizeTitle(String title) {
        String trimmed = title == null ? "" : title.trim();
        if (trimmed.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "标题不能为空");
        }
        if (trimmed.length() > MAX_TITLE_CHARS) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "标题不能超过 " + MAX_TITLE_CHARS + " 字符");
        }
        return trimmed;
    }

    /** 单段正文上限校验；null / 空串允许。 */
    private void requireParagraphLength(String label, String value) {
        if (value != null && value.length() > MAX_PARAGRAPH_CHARS) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    label + "不能超过 " + MAX_PARAGRAPH_CHARS + " 字符");
        }
    }

    private SpecDocumentItem toItem(SpecDocument doc) {
        return new SpecDocumentItem(
                doc.getId(),
                doc.getTitle(),
                doc.getRequirement(),
                doc.getDesign(),
                doc.getTasks(),
                doc.getCreatedAt(),
                doc.getUpdatedAt());
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}

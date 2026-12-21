package com.verbot.memory.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.memory.dto.response.CallbackGlobalMemoryResolveData;
import com.verbot.memory.dto.response.CallbackGlobalMemoryResolveItem;
import com.verbot.memory.repository.GlobalMemoryAuthorityRepository;
import com.verbot.memory.repository.VisibleGlobalMemory;

import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;

/**
 * 共享记忆权威回读（CLC-R1 / R1-A，01 §3.1）。
 *
 * <p>只读：不写任何表、不触发幂等 claim。仅返回 approved、未删除、未过期的记忆，
 * 正文以 MySQL 当前值为准；未命中的 ID 不返回。</p>
 */
@Service
public class GlobalMemoryAuthorityService {

    /** 单次回读 ID 上限（契约冻结）。 */
    public static final int MAX_RESOLVE_IDS = 32;

    private final GlobalMemoryAuthorityRepository repository;

    public GlobalMemoryAuthorityService(GlobalMemoryAuthorityRepository repository) {
        this.repository = repository;
    }

    public CallbackGlobalMemoryResolveData resolve(long userId, List<Long> memoryIds) {
        if (userId <= 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "user_id 非法");
        }
        if (memoryIds == null || memoryIds.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "memory_ids 不能为空");
        }
        if (memoryIds.size() > MAX_RESOLVE_IDS) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "memory_ids 最多 " + MAX_RESOLVE_IDS + " 个");
        }
        LinkedHashSet<Long> unique = new LinkedHashSet<>();
        for (Long id : memoryIds) {
            if (id == null || id <= 0) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "memory_ids 必须是正整数");
            }
            unique.add(id);
        }
        if (unique.size() > MAX_RESOLVE_IDS) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "memory_ids 最多 " + MAX_RESOLVE_IDS + " 个");
        }
        if (!repository.userExists(userId)) {
            // 与 401 一样不泄露记忆存在性：用户不存在时整批 404。
            throw new BusinessException(ResultCode.NOT_FOUND, "用户不存在");
        }
        List<Long> sorted = new ArrayList<>(unique);
        sorted.sort(Long::compareTo);
        List<CallbackGlobalMemoryResolveItem> items = repository.findVisible(userId, sorted).stream()
                .map(GlobalMemoryAuthorityService::toItem)
                .toList();
        return new CallbackGlobalMemoryResolveData(items);
    }

    /** 共享记忆 FULLTEXT 检索上限（契约口径与向量召回候选池一致：top 20）。 */
    public static final int MAX_SEARCH_TOP_K = 20;

    /**
     * 共享记忆 FULLTEXT ngram 检索（LA-2 / LA-07）。
     *
     * <p>只读；只返回 visible（approved、未删除、未过期）记录；与向量候选一起供
     * Python 做 RRF 融合。索引缺失/数据库异常直接抛出，由 Python 标记降级。</p>
     */
    public com.verbot.memory.dto.response.CallbackGlobalMemorySearchData searchFulltext(
            long userId, String query, int topK) {
        if (userId <= 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "user_id 非法");
        }
        String text = query == null ? "" : query.trim();
        if (text.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "q 不能为空");
        }
        if (text.length() > 500) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "q 不能超过 500 字符");
        }
        if (topK < 1 || topK > MAX_SEARCH_TOP_K) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "top_k 必须在 1-" + MAX_SEARCH_TOP_K + " 之间");
        }
        if (!repository.userExists(userId)) {
            throw new BusinessException(ResultCode.NOT_FOUND, "用户不存在");
        }
        return new com.verbot.memory.dto.response.CallbackGlobalMemorySearchData(
                repository.searchVisibleFulltext(userId, text, topK));
    }

    private static CallbackGlobalMemoryResolveItem toItem(VisibleGlobalMemory memory) {
        return new CallbackGlobalMemoryResolveItem(
                memory.memoryId(),
                memory.category(),
                memory.content(),
                memory.version(),
                memory.validUntil(),
                memory.utilityScore(),
                memory.confidence(),
                memory.verified());
    }
}

package com.verbot.site.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.file.service.WorkspaceFileAccess;
import com.verbot.site.dto.request.SiteCreateRequest;
import com.verbot.site.dto.response.SiteItem;
import com.verbot.site.entity.DeployedSite;
import com.verbot.site.mapper.DeployedSiteMapper;
import com.verbot.task.entity.Task;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.stereotype.Service;

import java.nio.file.Path;
import java.security.SecureRandom;
import java.util.List;
import java.util.Locale;

/**
 * 站点发布实现（只登记映射，不复制文件）。
 */
@Service
public class SiteServiceImpl implements SiteService {

    private static final int MAX_SITES_RETURNED = 100;

    private static final SecureRandom RANDOM = new SecureRandom();

    private static final char[] HEX = "0123456789abcdef".toCharArray();

    private final DeployedSiteMapper siteMapper;

    private final WorkspaceFileAccess fileAccess;

    public SiteServiceImpl(DeployedSiteMapper siteMapper, WorkspaceFileAccess fileAccess) {
        this.siteMapper = siteMapper;
        this.fileAccess = fileAccess;
    }

    @Override
    public SiteItem create(SiteCreateRequest request) {
        long userId = requireLoginUserId();
        if (request == null || request.taskId() == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "缺少 task_id");
        }
        Task task = fileAccess.requireOwnedTask(request.taskId(), userId);
        Path root = fileAccess.workspaceRoot(task);

        String entry = normalizeEntry(request.entryPath());
        // 入口必须存在（不允许发布一个打不开的站点）
        fileAccess.resolve(root, entry, false);

        String name = normalizeName(request.name(), task.getTitle());
        DeployedSite site = new DeployedSite();
        site.setUserId(userId);
        site.setTaskId(task.getId());
        site.setName(name);
        site.setWorkspacePath(task.getWorkspacePath());
        site.setEntryPath(entry);
        site.setToken(newToken());
        site.setStatus("active");
        site.setIsDeleted(0);
        siteMapper.insert(site);
        return toItem(site);
    }

    @Override
    public List<SiteItem> list(Long taskId) {
        long userId = requireLoginUserId();
        LambdaQueryWrapper<DeployedSite> wrapper = Wrappers.<DeployedSite>lambdaQuery()
                .eq(DeployedSite::getUserId, userId)
                .eq(DeployedSite::getIsDeleted, 0)
                .orderByDesc(DeployedSite::getCreatedAt)
                .last("LIMIT " + MAX_SITES_RETURNED);
        if (taskId != null) {
            wrapper.eq(DeployedSite::getTaskId, taskId);
        }
        return siteMapper.selectList(wrapper).stream().map(this::toItem).toList();
    }

    @Override
    public void delete(long siteId) {
        long userId = requireLoginUserId();
        DeployedSite site = siteMapper.selectById(siteId);
        if (site == null || Integer.valueOf(1).equals(site.getIsDeleted())
                || site.getUserId() == null || site.getUserId() != userId) {
            throw new BusinessException(ResultCode.NOT_FOUND, "站点不存在");
        }
        site.setIsDeleted(1);
        siteMapper.updateById(site);
    }

    @Override
    public DeployedSite requireByToken(String token) {
        if (token == null || token.isBlank()) {
            throw new BusinessException(ResultCode.NOT_FOUND, "站点不存在");
        }
        LambdaQueryWrapper<DeployedSite> wrapper = Wrappers.<DeployedSite>lambdaQuery()
                .eq(DeployedSite::getToken, token.trim().toLowerCase(Locale.ROOT))
                .eq(DeployedSite::getIsDeleted, 0)
                .last("LIMIT 1");
        DeployedSite site = siteMapper.selectOne(wrapper);
        if (site == null || !"active".equalsIgnoreCase(site.getStatus())) {
            throw new BusinessException(ResultCode.NOT_FOUND, "站点不存在或已暂停");
        }
        return site;
    }

    private SiteItem toItem(DeployedSite site) {
        return new SiteItem(
                site.getId(),
                site.getTaskId(),
                site.getName(),
                site.getEntryPath(),
                "/api/v1/public-sites/" + site.getToken() + "/",
                site.getStatus(),
                site.getCreatedAt());
    }

    private static String normalizeEntry(String raw) {
        String value = raw == null ? "" : raw.trim().replace('\\', '/');
        while (value.startsWith("/")) {
            value = value.substring(1);
        }
        if (value.isEmpty()) {
            return "index.html";
        }
        if (value.contains("..")) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "入口路径非法");
        }
        return value;
    }

    private static String normalizeName(String raw, String fallback) {
        String value = raw == null ? "" : raw.trim();
        if (value.isEmpty()) {
            value = fallback == null ? "" : fallback.trim();
        }
        if (value.isEmpty()) {
            value = "未命名站点";
        }
        return value.length() > 100 ? value.substring(0, 100) : value;
    }

    private static String newToken() {
        byte[] bytes = new byte[16];
        RANDOM.nextBytes(bytes);
        char[] chars = new char[32];
        for (int i = 0; i < bytes.length; i++) {
            int value = bytes[i] & 0xFF;
            chars[i * 2] = HEX[value >>> 4];
            chars[i * 2 + 1] = HEX[value & 0x0F];
        }
        return new String(chars);
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}

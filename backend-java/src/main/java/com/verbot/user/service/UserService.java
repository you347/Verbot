package com.verbot.user.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.auth.entity.User;
import com.verbot.auth.mapper.UserMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.user.dto.request.UserProfileUpdateRequest;
import com.verbot.user.dto.request.UserSettingsUpdateRequest;
import com.verbot.user.dto.response.TtsScenes;
import com.verbot.user.dto.response.UserProfile;
import com.verbot.user.dto.response.UserSettings;
import com.verbot.user.entity.UserSetting;
import com.verbot.user.mapper.UserSettingMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;

/**
 * 用户模块服务实现。
 *
 * <p>用途：个人资料与用户设置（播报开关、播报场景、音量、主题、语言、工作区路径）读写。
 * 对应表 {@code users}（复用 {@link UserMapper}）与 {@code user_settings}
 * （{@link UserSettingMapper}）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第三节（tag: user）；
 * {@code database/schema.sql} users / user_settings 表定义。</p>
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：一律以 {@link StpUtil#getLoginIdAsLong()} 取当前用户，
 *       所有查询/写入强制带 {@code user_id}（doc/安全沙箱设计.md §六）；</li>
 *   <li>JSON 承载：{@code tts_scenes} / {@code workspace_paths} 为 JSON 列，实体以原始
 *       字符串承载，本类用 Jackson 3 {@link ObjectMapper} 在字符串与
 *       {@link TtsScenes} / {@code List<String>} 间互转；</li>
 *   <li>GET settings 首次访问：按 user_id 查不到时以默认值 INSERT 一行后再返回；</li>
 *   <li>PUT settings 部分更新：仅覆盖请求中出现的字段；{@code ttsScenes} 按子字段合并；</li>
 *   <li>PUT profile：username 改则查重（被他人占用抛 409 {@code ACCOUNT_EXISTS}）；
 *       传了 email 则拒绝（重绑需验证码，走 bind-email 流程）。</li>
 * </ul>
 *
 * <p>安全说明：错误码仅复用冻结的 {@link ResultCode}，未新增码值。</p>
 */
@Service
public class UserService {

    private static final Logger log = LoggerFactory.getLogger(UserService.class);

    private static final boolean DEFAULT_TTS_ENABLED = true;

    private static final int DEFAULT_TTS_VOLUME = 80;

    private static final String DEFAULT_TTS_SCENES_JSON =
            "{\"error\":true,\"waiting_input\":true,\"done\":false,\"status_change\":true}";

    private static final String DEFAULT_THEME = "dark";

    private static final String DEFAULT_LANGUAGE = "zh-CN";

    private static final String DEFAULT_WORKSPACE_PATHS_JSON = "[]";

    private static final String BIND_EMAIL_HINT = "邮箱变更请通过 /api/v1/auth/bind-email 流程（需验证码）";

    private final UserMapper userMapper;

    private final UserSettingMapper userSettingMapper;

    private final ObjectMapper objectMapper;

    public UserService(UserMapper userMapper,
                       UserSettingMapper userSettingMapper,
                       ObjectMapper objectMapper) {
        this.userMapper = userMapper;
        this.userSettingMapper = userSettingMapper;
        this.objectMapper = objectMapper;
    }

    // ---------------------------------------------------------------------
    // 个人资料
    // ---------------------------------------------------------------------

    /** 查询当前用户个人资料（{@code GET /api/v1/users/profile}）。 */
    public UserProfile getProfile() {
        return toProfile(findActiveUser(requireLoginUserId()));
    }

    /** 更新当前用户个人资料（{@code PUT /api/v1/users/profile}），仅覆盖非 null 字段。 */
    @Transactional
    public UserProfile updateProfile(UserProfileUpdateRequest request) {
        long userId = requireLoginUserId();
        User user = findActiveUser(userId);

        boolean changed = false;
        if (request.getUsername() != null) {
            ensureUsernameAvailable(request.getUsername(), userId);
            user.setUsername(request.getUsername());
            changed = true;
        }
        if (request.getEmail() != null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, BIND_EMAIL_HINT);
        }
        if (request.getAvatarUrl() != null) {
            user.setAvatarUrl(request.getAvatarUrl());
            changed = true;
        }
        if (changed) {
            userMapper.updateById(user);
        }
        return toProfile(user);
    }

    // ---------------------------------------------------------------------
    // 用户设置
    // ---------------------------------------------------------------------

    /** 查询当前用户设置（{@code GET /api/v1/users/settings}），不存在则以默认值初始化后返回。 */
    @Transactional
    public UserSettings getSettings() {
        return toSettings(loadOrInitSetting(requireLoginUserId()));
    }

    /** 更新当前用户设置（{@code PUT /api/v1/users/settings}），仅覆盖请求中出现字段。 */
    @Transactional
    public UserSettings updateSettings(UserSettingsUpdateRequest request) {
        UserSetting setting = loadOrInitSetting(requireLoginUserId());

        boolean changed = false;
        if (request.getTtsEnabled() != null) {
            setting.setTtsEnabled(request.getTtsEnabled());
            changed = true;
        }
        if (request.getTtsVolume() != null) {
            setting.setTtsVolume(request.getTtsVolume());
            changed = true;
        }
        if (request.getTheme() != null) {
            setting.setTheme(request.getTheme());
            changed = true;
        }
        if (request.getWorkspacePaths() != null) {
            setting.setWorkspacePaths(toJson(request.getWorkspacePaths()));
            changed = true;
        }
        if (request.getDefaultTokenBudget() != null) {
            // 0 视为"清除限制"：前端传 0 比传 null 更明确（null 会被当成"不修改"）
            setting.setDefaultTokenBudget(request.getDefaultTokenBudget() > 0
                    ? request.getDefaultTokenBudget() : null);
            changed = true;
        }
        if (request.getTtsScenes() != null) {
            setting.setTtsScenes(toJson(mergeTtsScenes(setting.getTtsScenes(), request.getTtsScenes())));
            changed = true;
        }
        if (changed) {
            setting.setUpdatedAt(LocalDateTime.now());
            userSettingMapper.updateById(setting);
        }
        return toSettings(setting);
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

    private User findActiveUser(long userId) {
        User user = userMapper.selectOne(Wrappers.<User>lambdaQuery()
                .eq(User::getId, userId)
                .eq(User::getIsDeleted, false)
                .last("LIMIT 1"));
        if (user == null) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        return user;
    }

    private void ensureUsernameAvailable(String username, long excludeUserId) {
        Long occupied = userMapper.selectCount(Wrappers.<User>lambdaQuery()
                .eq(User::getUsername, username)
                .ne(User::getId, excludeUserId));
        if (occupied != null && occupied > 0) {
            throw new BusinessException(ResultCode.ACCOUNT_EXISTS);
        }
    }

    private UserSetting loadOrInitSetting(long userId) {
        UserSetting setting = userSettingMapper.selectOne(Wrappers.<UserSetting>lambdaQuery()
                .eq(UserSetting::getUserId, userId)
                .last("LIMIT 1"));
        if (setting != null) {
            return setting;
        }
        UserSetting created = new UserSetting();
        created.setUserId(userId);
        created.setTtsEnabled(DEFAULT_TTS_ENABLED);
        created.setTtsVolume(DEFAULT_TTS_VOLUME);
        created.setTtsScenes(DEFAULT_TTS_SCENES_JSON);
        created.setTheme(DEFAULT_THEME);
        created.setLanguage(DEFAULT_LANGUAGE);
        created.setWorkspacePaths(DEFAULT_WORKSPACE_PATHS_JSON);
        userSettingMapper.insert(created);
        return created;
    }

    private UserProfile toProfile(User user) {
        UserProfile profile = new UserProfile();
        profile.setUserId(user.getId());
        profile.setUsername(user.getUsername());
        profile.setPhone(user.getPhone());
        profile.setEmail(user.getEmail());
        profile.setHasEmail(user.getEmail() != null);
        profile.setAvatarUrl(user.getAvatarUrl());
        profile.setBirthday(user.getBirthday());
        return profile;
    }

    private UserSettings toSettings(UserSetting setting) {
        UserSettings settings = new UserSettings();
        settings.setTtsEnabled(setting.getTtsEnabled());
        settings.setTtsVolume(setting.getTtsVolume());
        settings.setTtsScenes(parseTtsScenes(setting.getTtsScenes()));
        settings.setTheme(setting.getTheme());
        settings.setLanguage(setting.getLanguage());
        settings.setWorkspacePaths(parseWorkspacePaths(setting.getWorkspacePaths()));
        settings.setDefaultTokenBudget(setting.getDefaultTokenBudget());
        return settings;
    }

    private TtsScenes mergeTtsScenes(String existingJson, TtsScenes patch) {
        TtsScenes merged = parseTtsScenes(existingJson);
        if (merged == null) {
            merged = defaultTtsScenes();
        }
        if (patch.getError() != null) {
            merged.setError(patch.getError());
        }
        if (patch.getWaitingInput() != null) {
            merged.setWaitingInput(patch.getWaitingInput());
        }
        if (patch.getDone() != null) {
            merged.setDone(patch.getDone());
        }
        if (patch.getStatusChange() != null) {
            merged.setStatusChange(patch.getStatusChange());
        }
        return merged;
    }

    private TtsScenes defaultTtsScenes() {
        TtsScenes scenes = new TtsScenes();
        scenes.setError(Boolean.TRUE);
        scenes.setWaitingInput(Boolean.TRUE);
        scenes.setDone(Boolean.FALSE);
        scenes.setStatusChange(Boolean.TRUE);
        return scenes;
    }

    private TtsScenes parseTtsScenes(String json) {
        if (!StringUtils.hasText(json)) {
            return null;
        }
        try {
            return objectMapper.readValue(json, TtsScenes.class);
        } catch (RuntimeException e) {
            log.warn("用户设置 tts_scenes 反序列化失败，返回 null");
            return null;
        }
    }

    private List<String> parseWorkspacePaths(String json) {
        if (!StringUtils.hasText(json)) {
            return new ArrayList<>();
        }
        try {
            List<String> paths = objectMapper.readValue(json, new TypeReference<List<String>>() {
            });
            return paths != null ? paths : new ArrayList<>();
        } catch (RuntimeException e) {
            log.warn("用户设置 workspace_paths 反序列化失败，返回空列表");
            return new ArrayList<>();
        }
    }

    private String toJson(Object value) {
        try {
            return objectMapper.writeValueAsString(value);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "用户设置序列化失败");
        }
    }
}
package com.verbot.user.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.user.dto.request.UserProfileUpdateRequest;
import com.verbot.user.dto.request.UserSettingsUpdateRequest;
import com.verbot.user.dto.response.UserProfile;
import com.verbot.user.dto.response.UserSettings;
import com.verbot.user.service.UserService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 用户模块接口，路径与 {@code contracts/openapi/java-api.yaml} 第三节（tag: user）严格一致。
 *
 * <p>鉴权：全部需登录（{@code SaTokenConfig} 仅放行 {@code /api/v1/auth/**} 等）；
 * 当前用户由 {@link UserService} 内部从 Sa-Token 登录态取得，所有查询带 {@code user_id}
 * 做多用户隔离。</p>
 */
@RestController
@RequestMapping("/api/v1/users")
public class UserController {

    private final UserService userService;

    public UserController(UserService userService) {
        this.userService = userService;
    }

    @GetMapping("/profile")
    public ApiResponse<UserProfile> getProfile() {
        return ApiResponse.ok(userService.getProfile());
    }

    @PutMapping("/profile")
    public ApiResponse<UserProfile> updateProfile(@Valid @RequestBody UserProfileUpdateRequest request) {
        return ApiResponse.ok(userService.updateProfile(request));
    }

    @GetMapping("/settings")
    public ApiResponse<UserSettings> getSettings() {
        return ApiResponse.ok(userService.getSettings());
    }

    @PutMapping("/settings")
    public ApiResponse<UserSettings> updateSettings(@Valid @RequestBody UserSettingsUpdateRequest request) {
        return ApiResponse.ok(userService.updateSettings(request));
    }
}
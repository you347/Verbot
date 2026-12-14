package com.verbot.spec.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.spec.dto.SpecCreateRequest;
import com.verbot.spec.dto.SpecDocumentItem;
import com.verbot.spec.dto.SpecUpdateRequest;
import com.verbot.spec.service.SpecService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * 规格文档接口（右栏「规格文档」面板）。
 *
 * <ul>
 *   <li>GET    /api/v1/specs        列表（按更新时间倒序，仅当前用户）</li>
 *   <li>POST   /api/v1/specs        新建</li>
 *   <li>GET    /api/v1/specs/{id}   详情</li>
 *   <li>PUT    /api/v1/specs/{id}   修改（null = 不修改）</li>
 *   <li>DELETE /api/v1/specs/{id}   删除</li>
 * </ul>
 */
@RestController
@RequestMapping("/api/v1/specs")
public class SpecController {

    private final SpecService specService;

    public SpecController(SpecService specService) {
        this.specService = specService;
    }

    @GetMapping
    public ApiResponse<List<SpecDocumentItem>> list() {
        return ApiResponse.ok(specService.list());
    }

    @PostMapping
    public ApiResponse<SpecDocumentItem> create(@Valid @RequestBody SpecCreateRequest request) {
        return ApiResponse.ok(specService.create(request));
    }

    @GetMapping("/{id}")
    public ApiResponse<SpecDocumentItem> get(@PathVariable("id") long id) {
        return ApiResponse.ok(specService.get(id));
    }

    @PutMapping("/{id}")
    public ApiResponse<SpecDocumentItem> update(
            @PathVariable("id") long id,
            @Valid @RequestBody SpecUpdateRequest request) {
        return ApiResponse.ok(specService.update(id, request));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable("id") long id) {
        specService.delete(id);
        return ApiResponse.ok(null);
    }
}

package com.verbot.output.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.output.dto.request.OutputUpdateRequest;
import com.verbot.output.dto.response.OutputContentData;
import com.verbot.output.dto.response.OutputDeleteData;
import com.verbot.output.dto.response.OutputDetail;
import com.verbot.output.dto.response.OutputDownload;
import com.verbot.output.dto.response.OutputListItem;
import com.verbot.output.dto.response.OutputPreviewData;
import com.verbot.output.service.OutputService;

import jakarta.validation.Valid;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.ContentDisposition;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.nio.charset.StandardCharsets;

/**
 * 产出模块接口，路径与 {@code contracts/openapi/java-api.yaml} 第九节严格一致。
 *
 * <p>鉴权：需登录；越权访问他人产出返回 40401。</p>
 *
 * <p>写入侧（新建产出记录）由 Python 回调 {@code POST /api/v1/callback/outputs} 完成，不属本模块。</p>
 */
@RestController
@RequestMapping("/api/v1/outputs")
public class OutputController {

    private static final Logger log = LoggerFactory.getLogger(OutputController.class);

    private final OutputService outputService;

    public OutputController(OutputService outputService) {
        this.outputService = outputService;
    }

    /**
     * GET /api/v1/outputs —— 产出列表（分页，可按 agent_id / file_type / task_id 过滤）。
     *
     * <p>R-07 additive：{@code task_id} 为服务端过滤（归属校验失败 40401），前端不再拉
     * 100 条后浏览器过滤；{@code job_id} 是 Harness Phase 1（H1）预留参数，当前忽略并
     * WARN，不返回 400（不破坏旧前端/灰度客户端）。</p>
     */
    @GetMapping
    public ApiResponse<PageResult<OutputListItem>> list(
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size,
            @RequestParam(value = "agent_id", required = false) Long agentId,
            @RequestParam(value = "file_type", required = false) String fileType,
            @RequestParam(value = "task_id", required = false) Long taskId,
            @RequestParam(value = "job_id", required = false) String jobId) {
        if (jobId != null && !jobId.isBlank()) {
            log.warn("outputs 列表收到 job_id 过滤（H1 前未启用，已忽略）：job_id={}", jobId);
        }
        return ApiResponse.ok(outputService.list(page, size, agentId, fileType, taskId));
    }

    /** GET /api/v1/outputs/{output_id} —— 产出详情。 */
    @GetMapping("/{output_id}")
    public ApiResponse<OutputDetail> getDetail(@PathVariable("output_id") long outputId) {
        return ApiResponse.ok(outputService.getDetail(outputId));
    }

    /** PUT /api/v1/outputs/{output_id} —— 更新产出（file_name / tags）。 */
    @PutMapping("/{output_id}")
    public ApiResponse<OutputDetail> update(@PathVariable("output_id") long outputId,
                                            @Valid @RequestBody OutputUpdateRequest request) {
        return ApiResponse.ok(outputService.update(outputId, request));
    }

    /**
     * GET /api/v1/outputs/{output_id}/content —— 读取产出文件的文本内容。
     *
     * <p>供前端预览与"同名产出版本对比"使用。仅文本类扩展名；二进制返回 40001。</p>
     */
    @GetMapping("/{output_id}/content")
    public ApiResponse<OutputContentData> getContent(@PathVariable("output_id") long outputId) {
        return ApiResponse.ok(outputService.readContent(outputId));
    }

    /**
     * GET /api/v1/outputs/{output_id}/preview —— Office（docx/xlsx）结构化预览。
     *
     * <p>D1-3 additive：只读、owner-only；文件读取与 content/download 一致（快照优先）。
     * 非 word/excel 类型返回 40001，前端继续使用既有文本/图片/PDF 预览路径。</p>
     */
    @GetMapping("/{output_id}/preview")
    public ApiResponse<OutputPreviewData> preview(@PathVariable("output_id") long outputId) {
        return ApiResponse.ok(outputService.preview(outputId));
    }

    /**
     * GET /api/v1/outputs/{output_id}/download —— 流式下载产出文件（任意类型）。
     *
     * <p>与文本预览共用快照优先的解析规则；文件不整读进内存。
     * 错误（401/40401/40001/50001）仍由统一异常处理器返回 JSON。</p>
     */
    @GetMapping("/{output_id}/download")
    public ResponseEntity<Resource> download(@PathVariable("output_id") long outputId) {
        OutputDownload download = outputService.prepareDownload(outputId);
        ContentDisposition disposition = ContentDisposition.attachment()
                .filename(download.fileName(), StandardCharsets.UTF_8)
                .build();
        return ResponseEntity.ok()
                .contentType(MediaType.parseMediaType(download.contentType()))
                .contentLength(download.size())
                .header(HttpHeaders.CONTENT_DISPOSITION, disposition.toString())
                .header("X-Content-Type-Options", "nosniff")
                .header(HttpHeaders.CACHE_CONTROL, "private, no-store")
                .body(new FileSystemResource(download.path()));
    }

    /** DELETE /api/v1/outputs/{output_id} —— 软删除产出。 */
    @DeleteMapping("/{output_id}")
    public ApiResponse<OutputDeleteData> delete(@PathVariable("output_id") long outputId) {
        return ApiResponse.ok(outputService.delete(outputId));
    }
}

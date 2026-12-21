package com.verbot.common.exception;

import cn.dev33.satoken.exception.NotLoginException;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.crash.CrashReportService;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.ConstraintViolationException;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.validation.BindException;
import org.springframework.validation.FieldError;
import org.springframework.web.HttpRequestMethodNotSupportedException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingServletRequestParameterException;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.multipart.support.MissingServletRequestPartException;
import org.springframework.web.servlet.resource.NoResourceFoundException;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.util.stream.Collectors;

/**
 * 全局异常处理器。
 *
 * <p>用途：把 Service/Controller 抛出的异常统一转换为项目统一响应体
 * {@code {code, message, data}}，并映射恰当的 HTTP 状态码。</p>
 *
 * <p>依据契约：{@code doc/电子规划/p1/P1落地设计.md §九（错误码）}、
 * {@code doc/架构决策记录.md §五（common 模块：统一响应体、全局异常，不把堆栈/密钥回显给客户端）}。</p>
 *
 * <p>安全说明：仅对非预期异常记录完整堆栈到服务端日志；返回给客户端的 message
 * 一律为业务文案或固定提示，绝不回显堆栈、SQL、Token、密钥。</p>
 */
@RestControllerAdvice
public class GlobalExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(GlobalExceptionHandler.class);

    /** 崩溃上报服务（可选注入：独立 MockMvc 单测直接 new 本类时保持无参构造可用）。 */
    @Autowired(required = false)
    private CrashReportService crashReportService;

    /** 业务异常：按冻结错误码返回。 */
    @ExceptionHandler(BusinessException.class)
    public ResponseEntity<ApiResponse<Void>> handleBusinessException(BusinessException ex) {
        log.warn("业务异常 code={} message={}", ex.getCode(), ex.getMessage());
        return ResponseEntity.status(resolveHttpStatus(ex.getCode()))
                .body(ApiResponse.fail(ex.getCode(), ex.getMessage()));
    }

    /**
     * 计划状态冲突（T32）：契约要求 HTTP 409，但冻结码表无「任务状态冲突」业务码。
     *
     * <p>按约定映射为 **409 + body code 40001 + 可读 message**，不擅自扩充 {@link ResultCode}。</p>
     */
    @ExceptionHandler(PlanStateConflictException.class)
    public ResponseEntity<ApiResponse<Void>> handlePlanStateConflict(PlanStateConflictException ex) {
        log.warn("计划状态冲突：{}", ex.getMessage());
        return ResponseEntity.status(HttpStatus.CONFLICT)
                .body(ApiResponse.fail(ResultCode.PARAM_INVALID, ex.getMessage()));
    }

    /**
     * 上游依赖暂不可用（如 Python 快照服务不可达 / 5xx）：HTTP 503 + 业务码 50001。
     *
     * <p>契约 {@code /tasks/{task_id}/changes} 明确要求：快照服务不可达不得伪装成
     * 「没有变更」；前端据此显示「证据暂不可用，可重试」。</p>
     */
    @ExceptionHandler(ServiceUnavailableException.class)
    public ResponseEntity<ApiResponse<Void>> handleServiceUnavailable(ServiceUnavailableException ex) {
        log.warn("上游服务不可用 code={} message={}", ex.getCode(), ex.getMessage());
        return ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE)
                .body(ApiResponse.fail(ex.getCode(), ex.getMessage()));
    }

    /**
     * 控制器主动抛出的 HTTP 状态（公开渲染入口用）：保留原状态码，不落成 500。
     *
     * <p>仅用于 {@code /api/v1/public-workspace/**} 与 {@code /api/v1/public-sites/**}
     * 这类 iframe 直连的只读入口；业务错误体仍用统一响应格式。</p>
     */
    @ExceptionHandler(ResponseStatusException.class)
    public ResponseEntity<ApiResponse<Void>> handleResponseStatus(ResponseStatusException ex) {
        int status = ex.getStatusCode().value();
        int code = status == 404 ? ResultCode.NOT_FOUND.getCode()
                : status == 403 ? ResultCode.FORBIDDEN.getCode()
                : ResultCode.PARAM_INVALID.getCode();
        String message = ex.getReason();
        if (message == null || message.isBlank()) {
            message = status == 404 ? "资源不存在" : "请求不合法";
        }
        return ResponseEntity.status(ex.getStatusCode()).body(ApiResponse.fail(code, message));
    }

    /** Sa-Token 未登录 / Token 失效：返回 401 + 冻结码 40101（契约 java-api.yaml）。 */
    @ExceptionHandler(NotLoginException.class)
    public ResponseEntity<ApiResponse<Void>> handleNotLogin(NotLoginException ex) {
        log.warn("未登录或 Token 失效: type={} message={}", ex.getType(), ex.getMessage());
        return ResponseEntity.status(HttpStatus.UNAUTHORIZED)
                .body(ApiResponse.fail(ResultCode.UNAUTHORIZED));
    }

    /** 请求体校验失败（@RequestBody + @Valid）。 */
    @ExceptionHandler(MethodArgumentNotValidException.class)
    public ResponseEntity<ApiResponse<Void>> handleMethodArgumentNotValid(MethodArgumentNotValidException ex) {
        String detail = ex.getBindingResult().getFieldErrors().stream()
                .map(this::formatFieldError)
                .collect(Collectors.joining("; "));
        return badRequest(detail);
    }

    /** 表单/参数绑定失败。 */
    @ExceptionHandler(BindException.class)
    public ResponseEntity<ApiResponse<Void>> handleBindException(BindException ex) {
        String detail = ex.getBindingResult().getFieldErrors().stream()
                .map(this::formatFieldError)
                .collect(Collectors.joining("; "));
        return badRequest(detail);
    }

    /** 方法参数级约束校验失败（@Validated + @RequestParam 等）。 */
    @ExceptionHandler(ConstraintViolationException.class)
    public ResponseEntity<ApiResponse<Void>> handleConstraintViolation(ConstraintViolationException ex) {
        String detail = ex.getConstraintViolations().stream()
                .map(v -> v.getPropertyPath() + " " + v.getMessage())
                .collect(Collectors.joining("; "));
        return badRequest(detail);
    }

    /** 缺少必填查询参数。 */
    @ExceptionHandler(MissingServletRequestParameterException.class)
    public ResponseEntity<ApiResponse<Void>> handleMissingParameter(MissingServletRequestParameterException ex) {
        return badRequest("缺少必填参数: " + ex.getParameterName());
    }

    /** 缺少 multipart 文件 part（如未选择文件）：返回 400 + 冻结码 40001。 */
    @ExceptionHandler(MissingServletRequestPartException.class)
    public ResponseEntity<ApiResponse<Void>> handleMissingPart(MissingServletRequestPartException ex) {
        log.warn("缺少上传文件 part: {}", ex.getRequestPartName());
        return badRequest("缺少上传文件: " + ex.getRequestPartName());
    }

    /** 上传文件超出大小限制（spring.servlet.multipart.max-file-size）：返回 400 + 冻结码 40001。 */
    @ExceptionHandler(MaxUploadSizeExceededException.class)
    public ResponseEntity<ApiResponse<Void>> handleMaxUploadSize(MaxUploadSizeExceededException ex) {
        log.warn("上传文件超出大小限制: {}", ex.getMessage());
        return badRequest("上传文件超出大小限制");
    }

    /** 查询参数类型不匹配（如 limit=abc）：返回 400 + 冻结码 40001。 */
    @ExceptionHandler(MethodArgumentTypeMismatchException.class)
    public ResponseEntity<ApiResponse<Void>> handleTypeMismatch(MethodArgumentTypeMismatchException ex) {
        return badRequest("参数类型错误: " + ex.getName());
    }

    /** 请求体不可读（JSON 解析失败 / 类型不匹配）。 */
    @ExceptionHandler(HttpMessageNotReadableException.class)
    public ResponseEntity<ApiResponse<Void>> handleNotReadable(HttpMessageNotReadableException ex) {
        log.warn("请求体解析失败: {}", ex.getMessage());
        return badRequest("请求体格式错误");
    }

    /** HTTP 方法不被支持（如误用 GET 调用 POST 接口）。 */
    @ExceptionHandler(HttpRequestMethodNotSupportedException.class)
    public ResponseEntity<ApiResponse<Void>> handleMethodNotSupported(HttpRequestMethodNotSupportedException ex) {
        log.warn("不支持的 HTTP 方法: {}", ex.getMessage());
        return ResponseEntity.status(HttpStatus.METHOD_NOT_ALLOWED)
                .body(ApiResponse.fail(ResultCode.NOT_FOUND));
    }

    /** 路由不存在（无对应 Controller 映射，落到静态资源解析）：返回 404 而非 500。 */
    @ExceptionHandler(NoResourceFoundException.class)
    public ResponseEntity<ApiResponse<Void>> handleNoResource(NoResourceFoundException ex) {
        log.warn("路由不存在: {}", ex.getMessage());
        return ResponseEntity.status(HttpStatus.NOT_FOUND)
                .body(ApiResponse.fail(ResultCode.NOT_FOUND));
    }

    /** 兜底：不向客户端暴露内部细节。 */
    @ExceptionHandler(Exception.class)
    public ResponseEntity<ApiResponse<Void>> handleUnexpected(Exception ex, HttpServletRequest request) {
        log.error("未预期异常", ex);
        if (crashReportService != null) {
            try {
                java.util.Map<String, Object> context = new java.util.LinkedHashMap<>();
                context.put("method", request == null ? "" : request.getMethod());
                context.put("path", request == null ? "" : request.getRequestURI());
                context.put("request_id", request == null ? "" : request.getHeader("X-Request-Id"));
                crashReportService.record("java-http", "unhandled_exception", ex, context);
            } catch (Exception ignored) {
                // 崩溃上报旁路不得影响响应
            }
        }
        return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR)
                .body(ApiResponse.fail(ResultCode.INTERNAL_ERROR));
    }

    private ResponseEntity<ApiResponse<Void>> badRequest(String detail) {
        String message = ResultCode.PARAM_INVALID.getMessage();
        if (detail != null && !detail.isBlank()) {
            message = message + ": " + detail;
        }
        return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                .body(ApiResponse.fail(ResultCode.PARAM_INVALID, message));
    }

    private String formatFieldError(FieldError error) {
        return error.getField() + " " + error.getDefaultMessage();
    }

    /**
     * 冻结业务码 -> HTTP 状态码映射。
     *
     * <p>契约 {@code java-api.yaml} 在响应定义中使用了 400/401/409/429 等 HTTP 状态，
     * 而 body 始终为统一响应体，故此处按业务码前缀映射 HTTP 状态。</p>
     */
    private HttpStatus resolveHttpStatus(int code) {
        return switch (code) {
            case 40001, 40002, 40003 -> HttpStatus.BAD_REQUEST;
            case 40101 -> HttpStatus.UNAUTHORIZED;
            case 40301 -> HttpStatus.FORBIDDEN;
            case 40401, 40402 -> HttpStatus.NOT_FOUND;
            case 40901, 40902, 40903 -> HttpStatus.CONFLICT;
            case 42901 -> HttpStatus.TOO_MANY_REQUESTS;
            default -> HttpStatus.INTERNAL_SERVER_ERROR;
        };
    }
}
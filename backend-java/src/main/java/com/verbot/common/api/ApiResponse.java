package com.verbot.common.api;

/**
 * 统一响应体。
 *
 * <p>用途：所有 HTTP 接口（含用户侧与内部回调）统一返回
 * {@code { "code": 200, "message": "成功", "data": { } }}（doc/电子规划/p1/P1落地设计.md §九）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.ApiResponse}；
 * 分页时 {@code data} 为 {@link PageResult}。</p>
 *
 * <p>命名说明：Java 字段保持 camelCase，对外由 Jackson 全局 snake_case 映射输出；
 * 本类三个字段均为单词，映射后与契约字段名一致（code / message / data）。</p>
 *
 * @param <T> 业务数据类型
 */
public class ApiResponse<T> {

    /** 业务状态码，200=成功；错误码见 {@link ResultCode}。 */
    private int code;

    /** 状态描述。 */
    private String message;

    /** 返回数据；无数据时为 null（Jackson 已配置 non_null，不输出空字段）。 */
    private T data;

    public ApiResponse() {
    }

    public ApiResponse(int code, String message, T data) {
        this.code = code;
        this.message = message;
        this.data = data;
    }

    /** 成功响应（无数据）。 */
    public static <T> ApiResponse<T> ok() {
        return new ApiResponse<>(ResultCode.SUCCESS.getCode(), ResultCode.SUCCESS.getMessage(), null);
    }

    /** 成功响应（携带数据）。 */
    public static <T> ApiResponse<T> ok(T data) {
        return new ApiResponse<>(ResultCode.SUCCESS.getCode(), ResultCode.SUCCESS.getMessage(), data);
    }

    /** 失败响应（按错误码枚举）。 */
    public static <T> ApiResponse<T> fail(ResultCode resultCode) {
        return new ApiResponse<>(resultCode.getCode(), resultCode.getMessage(), null);
    }

    /** 失败响应（自定义文案，仍沿用冻结的错误码）。 */
    public static <T> ApiResponse<T> fail(ResultCode resultCode, String message) {
        return new ApiResponse<>(resultCode.getCode(), message, null);
    }

    /** 失败响应（完全自定义 code 与 message，供异常兜底场景使用）。 */
    public static <T> ApiResponse<T> fail(int code, String message) {
        return new ApiResponse<>(code, message, null);
    }

    public int getCode() {
        return code;
    }

    public void setCode(int code) {
        this.code = code;
    }

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
    }

    public T getData() {
        return data;
    }

    public void setData(T data) {
        this.data = data;
    }
}
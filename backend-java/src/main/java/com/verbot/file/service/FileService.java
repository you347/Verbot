package com.verbot.file.service;

import com.verbot.file.dto.response.FileBrowseData;
import com.verbot.file.dto.response.FileUploadData;
import com.verbot.file.dto.response.WorkspaceFileContentData;
import com.verbot.file.dto.response.WorkspaceFileListData;
import com.verbot.file.dto.response.WorkspaceFilePreviewData;

import org.springframework.web.multipart.MultipartFile;

/**
 * 文件服务，路径与 {@code contracts/openapi/java-api.yaml}「十七、文件上传接口」一致。
 *
 * <p>职责：</p>
 * <ul>
 *   <li>把用户上传的附件落盘到本地可配置目录并登记 {@code uploaded_files} 表，
 *       返回服务端绝对路径供任务附件引用；多用户隔离：按 {@code user_id} 分子目录并写入归属；</li>
 *   <li>提供**只读**的目录浏览能力，供前端「工作区路径选择器」使用
 *       （浏览器 {@code showDirectoryPicker()} 拿不到绝对路径，改由服务端列目录）。</li>
 * </ul>
 */
public interface FileService {

    /**
     * 为当前登录用户保存上传文件。
     *
     * <p>文件为空 → 40001；落盘失败 → 50001。成功返回 {@link FileUploadData}
     * （含 uploaded_files.id 与服务端绝对路径）。</p>
     */
    FileUploadData upload(MultipartFile file);

    /**
     * 浏览服务端本地目录（**仅返回子目录**，不返回文件）。
     *
     * <p>{@code path} 为 {@code null}/空串时返回根列表（Windows 盘符 / Unix {@code /}）；
     * 路径不存在或不是目录 → 40001；无权限目录静默跳过（不暴露存在性）。</p>
     */
    FileBrowseData browse(String path);

    /**
     * 列出任务工作区目录（文件 + 子目录），用于右栏「文件」标签。
     *
     * <p>归属：任务必须属于当前登录用户；{@code path} 为相对工作区根的路径，
     * 空串 = 根。路径穿越/符号链接越界 → 403；不存在 → 404。</p>
     */
    WorkspaceFileListData listWorkspaceFiles(long taskId, String path);

    /** 读取工作区文本文件内容（上限 512KB；二进制返回 {@code binary=true} 空内容）。 */
    WorkspaceFileContentData readWorkspaceContent(long taskId, String path);

    /** 解析工作区文件的原始字节路径（下载/图片/PDF/HTML）。 */
    WorkspaceRawFile resolveWorkspaceRaw(long taskId, String path);

    /** docx/xlsx 结构化预览（复用产出预览解析器；其它类型 40001）。 */
    WorkspaceFilePreviewData previewWorkspaceOffice(long taskId, String path);
}
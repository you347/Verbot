package com.verbot.file.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.file.entity.UploadedFile;

/**
 * 用户上传附件数据访问，表 {@code uploaded_files}。
 *
 * <p>说明：由 {@code VerbotApplication} 上的 {@code @MapperScan("com.verbot.**.mapper")}
 * 统一扫描注册，无需在接口上再加 {@code @Mapper}。</p>
 */
public interface UploadedFileMapper extends BaseMapper<UploadedFile> {
}
package com.verbot.spec.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.spec.entity.SpecDocument;

import org.apache.ibatis.annotations.Mapper;

/** 规格文档数据访问，表 {@code spec_documents}。 */
@Mapper
public interface SpecDocumentMapper extends BaseMapper<SpecDocument> {
}

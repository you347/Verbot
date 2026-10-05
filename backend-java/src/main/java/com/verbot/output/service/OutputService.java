package com.verbot.output.service;

import org.springframework.stereotype.Service;

/**
 * 产出模块服务（空骨架）。
 *
 * <p>用途：承载产出文件的查询、分类更新与软删除，对应表 {@code outputs}。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第九节（tag: output）；
 * {@code database/schema.sql} outputs 表（file_type / tags / is_deleted）。</p>
 *
 * <p>TODO(P1)：实现 list / getDetail / update / softDelete；查询必须带 user_id 隔离，
 * 软删除置 is_deleted=1（不物理删除文件）。本文件为骨架，未包含任何方法或伪造数据。</p>
 */
@Service
public class OutputService {
}
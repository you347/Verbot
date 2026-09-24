package com.verbot.output.controller;

import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 产出模块接口（空骨架）。
 *
 * <p>用途：产出文件记录查询、分类更新、软删除（写入侧由 Python 回调
 * POST /api/v1/callback/outputs 完成）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第九节（tag: output）；职责见
 * {@code doc/架构决策记录.md} 五、Java 侧模块（责任：D）。</p>
 *
 * <p>契约端点清单：</p>
 * <ul>
 *   <li>GET    /api/v1/outputs                产出列表（可按类型/标签筛选）</li>
 *   <li>GET    /api/v1/outputs/{output_id}    产出详情</li>
 *   <li>PUT    /api/v1/outputs/{output_id}    更新（分类/标签）</li>
 *   <li>DELETE /api/v1/outputs/{output_id}    软删除（is_deleted=1）</li>
 * </ul>
 *
 * <p>TODO(P1)：补全端点与 Service，数据源 {@code outputs} 表（软删：is_deleted）。</p>
 */
@RestController
@RequestMapping("/api/v1/outputs")
public class OutputController {
}
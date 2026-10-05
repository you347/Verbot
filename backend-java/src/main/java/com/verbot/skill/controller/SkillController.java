package com.verbot.skill.controller;

import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * Skill 模块接口（空骨架，只读）。
 *
 * <p>用途：内置 Skill 列表与参数定义（只读，不做写操作）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第六节（tag: skill）；职责见
 * {@code doc/架构决策记录.md} 五、Java 侧模块（责任：D）。</p>
 *
 * <p>契约端点清单：</p>
 * <ul>
 *   <li>GET /api/v1/skills             内置 Skill 列表</li>
 *   <li>GET /api/v1/skills/{skill_id}  单个 Skill 详情（含参数定义）</li>
 * </ul>
 *
 * <p>TODO(P1)：补全只读查询，数据源为 {@code skills} 表（seed.sql 预置）。
 * 注意：内置 Skill 口径存在待确认项（工具型 vs 业务型），见 ADR 遗留问题第 4 条。</p>
 */
@RestController
@RequestMapping("/api/v1/skills")
public class SkillController {
}
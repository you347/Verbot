package com.verbot.task.service;

import com.verbot.task.entity.Task;

import java.util.List;

/**
 * 团队方案确认前组装好的成员（WB-14）：子任务行 + 收窄工具集 + 计划回显字段。
 *
 * <p>由 {@link TeamPlanService} 在事务外完成全部校验/组装；事务内只插入行、签发
 * 收窄 Mandate、建 run（复用 Stage B 路径），不在长事务里做网络调用。</p>
 *
 * @param child         已填充待插入的子任务（id 由插入回填）
 * @param effectiveTools 父 mandate ∩ 子 Agent 技能 ∩ 计划 allowlist（非空、已排序）
 * @param key           计划内成员 key
 * @param role          角色标签（回显/快照）
 * @param dependsOn     依赖的其它成员 key
 * @param budget        成员 token 预算（= child.tokenBudget）
 * @param critical      关键成员标记
 */
public record TeamPlanPreparedMember(Task child,
                                     List<String> effectiveTools,
                                     String key,
                                     String role,
                                     List<String> dependsOn,
                                     Integer budget,
                                     Boolean critical) {
}
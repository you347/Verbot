package com.verbot.task.service;

import com.verbot.task.entity.Task;

import java.util.List;

/**
 * 团队改派事务入参（WB-17 Stage C2）。
 *
 * <p>由 {@link TeamReassignService} 在事务外完成归属/快照/终态/预算/权限交集校验后组装；
 * {@link TeamReassignTxService#prepare(TeamReassignPrepared)} 在持父行锁后**复查**
 * 归属/父状态/预算/幂等，再一次性创建新子任务 + run + mandate。</p>
 *
 * @param userId       当前登录用户（owner-only）
 * @param parent       父任务（已校验顶层/归属；事务内锁行复核）
 * @param replacedTask 被替换成员子任务（属于该父；旧行保留）
 * @param replacedRunId 被替换成员的 run ID（最新 attempt；必须已结束）
 * @param agentId      新成员 Agent ID（缺省 = 被替换成员的 Agent）
 * @param childInput   新子任务 input_text（description + 角色 + 团队 brief，
 *                     或显式 description 缺省时沿用原成员输入）
 * @param budget       新成员 token 预算（≤ 父剩余；null = 父任务不限额）
 * @param critical     新成员 critical（仅回显/审计，不落 tasks 列）
 * @param allowedTools 有效工具集（父 mandate ∩ 原成员 mandate ∩ 新 Agent 技能；只收紧）
 * @param permissionMode 沿用的成员权限模式（来自 team_plan 快照；可为 null）
 * @param fingerprint  请求内容 SHA-256（幂等/防静默换人）
 */
record TeamReassignPrepared(long userId,
                            Task parent,
                            Task replacedTask,
                            String replacedRunId,
                            long agentId,
                            String childInput,
                            Integer budget,
                            boolean critical,
                            List<String> allowedTools,
                            String permissionMode,
                            String fingerprint) {
}
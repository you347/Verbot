package com.verbot.user.controller;

import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 用户模块接口（空骨架）。
 *
 * <p>用途：个人资料与用户设置（播报开关、播报场景、音量、主题、工作区路径）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第三节（tag: user）；职责见
 * {@code doc/架构决策记录.md} 五、Java 侧模块（责任：B）。</p>
 *
 * <p>契约端点清单：</p>
 * <ul>
 *   <li>GET  /api/v1/users/settings  查询用户设置</li>
 *   <li>PUT  /api/v1/users/settings  更新用户设置</li>
 *   <li>GET  /api/v1/users/profile   查询个人资料</li>
 *   <li>PUT  /api/v1/users/profile   更新个人资料</li>
 * </ul>
 *
 * <p>TODO(P1)：补全上述端点的映射、DTO 与 Service 调用；所有查询必须带 user_id 做多用户隔离。
 * 本文件为路由入口骨架，刻意不含任何方法或返回数据。</p>
 */
@RestController
@RequestMapping("/api/v1/users")
public class UserController {
}
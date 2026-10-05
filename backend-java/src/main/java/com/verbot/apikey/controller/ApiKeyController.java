package com.verbot.apikey.controller;

import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * API Key 模块接口（空骨架）。
 *
 * <p>用途：API Key 增删改查；密文 AES-256-GCM 加密存储，接口只返回掩码。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第四节（tag: apikey）；职责见
 * {@code doc/架构决策记录.md} 五、Java 侧模块（责任：B）。</p>
 *
 * <p>契约端点清单（注意路径段为 snake_case，不是 api-keys）：</p>
 * <ul>
 *   <li>GET    /api/v1/api_keys       密钥列表</li>
 *   <li>POST   /api/v1/api_keys       新建密钥</li>
 *   <li>PUT    /api/v1/api_keys/{id}  更新密钥</li>
 *   <li>DELETE /api/v1/api_keys/{id}  删除密钥</li>
 * </ul>
 *
 * <p>TODO(P1)：补全端点与 Service；安全基线要求密文用 AES-256-GCM、
 * 主密钥从环境变量注入、日志不打印明文、响应只回显 key_mask。</p>
 */
@RestController
@RequestMapping("/api/v1/api_keys")
public class ApiKeyController {
}
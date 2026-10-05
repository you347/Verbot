package com.verbot;

import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Verbot Java 后端启动类。
 *
 * <p>用途：Spring Boot 4.0.8 + JDK 21 后端服务的唯一入口，监听 8080，
 * 仅提供 HTTP REST 接口（不提供任何 WebSocket 端点）。</p>
 *
 * <p>依据契约：</p>
 * <ul>
 *   <li>{@code contracts/openapi/java-api.yaml} —— 对外接口唯一真源</li>
 *   <li>{@code contracts/openapi/python-internal.yaml} —— Java 调用 Python 的内部接口</li>
 *   <li>{@code doc/架构决策记录.md} —— 端口、职责边界与命名规范（已冻结）</li>
 * </ul>
 *
 * <p>职责边界：Java 管稳态（用户、配置、审计数据），不做 AI 判断；
 * Python 管动态（Agent 运行时、推理、语音、实时推送），不做身份认证。</p>
 *
 * <p>扫描说明：{@link MapperScan} 统一扫描各模块 {@code mapper} 包下的 MyBatis-Plus Mapper
 * 接口（{@code com.verbot.**.mapper}），Mapper 接口本身无需再加 {@code @Mapper}。</p>
 */
@SpringBootApplication
@MapperScan("com.verbot.**.mapper")
public class VerbotApplication {

    public static void main(String[] args) {
        SpringApplication.run(VerbotApplication.class, args);
    }
}
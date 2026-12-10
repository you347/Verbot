package com.verbot.integration.dto;

import java.util.List;

/**
 * 集成状态汇总（GET /api/v1/integrations/status）。
 *
 * @param python          Python 服务自身可达性
 * @param kwey            Kwey 状态
 * @param daymind         DayMind 状态
 * @param kweyBaseUrl     Kwey 地址（配置值回显，不含 token）
 * @param daymindBaseUrl  DayMind 地址
 * @param checkedAt       探测时间
 */
public record IntegrationStatusData(
        IntegrationTargetStatus python,
        IntegrationTargetStatus kwey,
        IntegrationTargetStatus daymind,
        String kweyBaseUrl,
        String daymindBaseUrl,
        String checkedAt) {

    public static IntegrationStatusData pythonDown(String detail) {
        return new IntegrationStatusData(
                new IntegrationTargetStatus(true, false, detail),
                IntegrationTargetStatus.unreachable("Python 服务不可用"),
                IntegrationTargetStatus.unreachable("Python 服务不可用"),
                null, null, null);
    }
}

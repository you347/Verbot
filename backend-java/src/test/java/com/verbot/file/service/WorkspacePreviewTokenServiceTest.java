package com.verbot.file.service;

import com.verbot.common.exception.BusinessException;
import com.verbot.file.dto.response.WorkspaceFileTicketData;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * {@link WorkspacePreviewTokenService} 签名与 fail-closed 行为测试。
 */
class WorkspacePreviewTokenServiceTest {

    @Test
    void issue_and_verify_roundtrip() {
        WorkspacePreviewTokenService service =
                new WorkspacePreviewTokenService("preview-secret-0123456789", "", 3600);

        WorkspaceFileTicketData ticket = service.issue(7L, 9L);
        long[] verified = service.verify(ticket.token());

        assertEquals(7L, verified[0]);
        assertEquals(9L, verified[1]);
    }

    @Test
    void falls_back_to_jwt_secret_when_preview_secret_blank() {
        WorkspacePreviewTokenService service =
                new WorkspacePreviewTokenService("", "jwt-secret-0123456789", 3600);

        WorkspaceFileTicketData ticket = service.issue(1L, 2L);

        assertEquals(1L, service.verify(ticket.token())[0]);
    }

    @Test
    void missing_secret_fails_closed_for_issue_and_verify() {
        WorkspacePreviewTokenService service = new WorkspacePreviewTokenService(" ", null, 3600);

        BusinessException issueEx = assertThrows(BusinessException.class,
                () -> service.issue(1L, 2L));
        BusinessException verifyEx = assertThrows(BusinessException.class,
                () -> service.verify("any.token"));

        assertTrue(issueEx.getCode() == 50001);
        assertTrue(verifyEx.getCode() == 40301);
    }

    @Test
    void tampered_token_is_rejected() {
        WorkspacePreviewTokenService service =
                new WorkspacePreviewTokenService("preview-secret-0123456789", "", 3600);
        String token = service.issue(7L, 9L).token();
        String tampered = token.substring(0, token.length() - 1)
                + (token.endsWith("A") ? "B" : "A");

        BusinessException ex = assertThrows(BusinessException.class, () -> service.verify(tampered));

        assertTrue(ex.getCode() == 40301);
    }
}

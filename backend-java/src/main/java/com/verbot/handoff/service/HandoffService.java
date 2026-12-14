package com.verbot.handoff.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.handoff.dto.CallbackTaskHandoffData;
import com.verbot.handoff.dto.CallbackTaskHandoffRequest;
import com.verbot.handoff.dto.CallbackTaskHandoffWriteData;
import com.verbot.handoff.repository.HandoffRepository;
import com.verbot.handoff.repository.HandoffRepository.HandoffRow;
import com.verbot.handoff.repository.HandoffRepository.TaskOwnership;
import com.verbot.handoff.support.CanonicalJson;
import com.verbot.handoff.support.HandoffSensitiveScanner;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;

import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Map;

/**
 * 交接契约写入/读取（CLC-R1 / H1，03 §4.1/§4.3/§5.2）。
 *
 * <p><b>写</b>：校验任务归属 → 契约版本/task_id/run_id/session_id 一致性 →
 * canonical JSON 大小 ≤16384 → 敏感信息扫描 → 重算 {@code handoff_hash} →
 * 按唯一键 {@code (task_id, run_id, handoff_hash)} 幂等只 INSERT。</p>
 *
 * <p><b>读</b>：校验任务归属 → 按 {@code id DESC LIMIT 1} 取最新（可限定 run）→
 * payload 超读取上限则 400 拒绝，不截断。</p>
 *
 * <p><b>只读/只追加</b>：本服务没有 UPDATE/DELETE 路径；GET 不写表、不推进任务状态。</p>
 *
 * <p><b>日志</b>：只记 task_id/user_id/run_id/handoff_hash/duplicate/长度，
 * 不记 payload 正文或任何密钥。</p>
 */
@Service
public class HandoffService {

    private static final Logger log = LoggerFactory.getLogger(HandoffService.class);

    /** 契约冻结上限（03 §4.1/§6：context_handoff_max_bytes=16384）。 */
    public static final int MAX_PAYLOAD_BYTES = 16384;

    /** 当前唯一支持的契约主版本。 */
    public static final int SUPPORTED_CONTRACT_VERSION = 1;

    /** task_handoffs.run_id 为 CHAR(36)。 */
    private static final int RUN_ID_MAX_LENGTH = 36;

    /** task_handoffs.session_id 为 VARCHAR(64)。 */
    private static final int SESSION_ID_MAX_LENGTH = 64;

    private static final TypeReference<Map<String, Object>> PAYLOAD_TYPE =
            new TypeReference<>() {
            };

    private final HandoffRepository repository;

    private final ObjectMapper objectMapper;

    public HandoffService(HandoffRepository repository, ObjectMapper objectMapper) {
        this.repository = repository;
        this.objectMapper = objectMapper;
    }

    // ==================================================================
    // 写入
    // ==================================================================

    /**
     * 写入一条交接契约。
     *
     * @return 落库行（幂等命中时为已有行，{@code duplicate=true}）
     * @throws BusinessException 40001 参数/大小/敏感/hash 非法；40401 任务不存在或不属于该用户
     */
    public CallbackTaskHandoffWriteData write(long taskId, CallbackTaskHandoffRequest request) {
        if (request == null) {
            throw badRequest("请求体不能为空");
        }
        Long userId = request.getUserId();
        if (userId == null) {
            throw badRequest("user_id 不能为空");
        }
        Integer contractVersion = request.getContractVersion();
        if (contractVersion == null) {
            throw badRequest("contract_version 不能为空");
        }
        Map<String, Object> payload = request.getPayloadJson();
        if (payload == null) {
            throw badRequest("payload_json 不能为空");
        }

        // 先校验归属：任务不存在/已删除/不属于该用户统一 404，不枚举。
        requireOwnedTask(taskId, userId);

        if (contractVersion != SUPPORTED_CONTRACT_VERSION) {
            throw badRequest("contract_version 当前仅支持 1");
        }
        long payloadContractVersion = requirePayloadLong(
                payload, "contract_version", "payload_json.contract_version 必须为整数");
        if (payloadContractVersion != SUPPORTED_CONTRACT_VERSION) {
            throw badRequest("payload_json.contract_version 当前仅支持 1");
        }
        if (payloadContractVersion != contractVersion.longValue()) {
            throw badRequest("contract_version 与 payload_json.contract_version 不一致");
        }

        long payloadTaskId = requirePayloadLong(
                payload, "task_id", "payload_json.task_id 必须为整数");
        if (payloadTaskId != taskId) {
            throw badRequest("payload_json.task_id 与路径 task_id 不一致");
        }

        String envelopeRunId = blankToNull(request.getRunId());
        String payloadRunId = optionalPayloadString(payload, "run_id");
        if (envelopeRunId != null && payloadRunId != null && !envelopeRunId.equals(payloadRunId)) {
            throw badRequest("run_id 与 payload_json.run_id 不一致");
        }
        String runId = normalizeStoredId(
                envelopeRunId != null ? envelopeRunId : payloadRunId,
                RUN_ID_MAX_LENGTH, "run_id");

        String envelopeSessionId = blankToNull(request.getSessionId());
        String payloadSessionId = optionalPayloadString(payload, "session_id");
        if (envelopeSessionId != null && payloadSessionId != null
                && !envelopeSessionId.equals(payloadSessionId)) {
            throw badRequest("session_id 与 payload_json.session_id 不一致");
        }
        String sessionId = normalizeStoredId(
                envelopeSessionId != null ? envelopeSessionId : payloadSessionId,
                SESSION_ID_MAX_LENGTH, "session_id");

        String canonicalPayload;
        try {
            canonicalPayload = CanonicalJson.canonicalize(payload);
        } catch (IllegalArgumentException ex) {
            throw badRequest("payload_json 不是可规范化的 JSON 对象");
        }
        byte[] canonicalBytes = canonicalPayload.getBytes(StandardCharsets.UTF_8);
        if (canonicalBytes.length > MAX_PAYLOAD_BYTES) {
            throw badRequest("payload_json 规范化后超过 " + MAX_PAYLOAD_BYTES + " 字节上限");
        }

        HandoffSensitiveScanner.Result scan = HandoffSensitiveScanner.scan(payload);
        if (scan.hit()) {
            // 只记字段路径，不记命中值/正文。
            log.warn("handoff 敏感信息命中，拒绝写入：task_id={} user_id={} fields={}",
                    taskId, userId, scan.fieldPaths());
            throw badRequest("payload_json 命中敏感信息，拒绝写入");
        }

        String handoffHash = sha256Hex(canonicalBytes);
        String declaredHash = blankToNull(request.getHandoffHash());
        if (declaredHash != null && !declaredHash.equals(handoffHash)) {
            throw badRequest("handoff_hash 与重算值不一致");
        }

        // 唯一键幂等：先读；并发插入由 DuplicateKeyException 兜底后重读赢家行。
        HandoffRow existing = repository.findByUniqueKey(taskId, runId, handoffHash);
        boolean duplicate = existing != null;
        if (existing == null) {
            try {
                long id = repository.insert(new HandoffRow(
                        null, taskId, userId, runId, sessionId, contractVersion,
                        handoffHash, canonicalPayload, null));
                existing = repository.findById(id);
            } catch (DuplicateKeyException ex) {
                existing = repository.findByUniqueKey(taskId, runId, handoffHash);
                if (existing == null) {
                    throw ex;
                }
                duplicate = true;
            }
            if (existing == null) {
                throw new IllegalStateException("task_handoffs 插入后无法读回落库行");
            }
        }

        log.info("handoff 写入：task_id={} user_id={} run_id={} handoff_hash={} duplicate={} bytes={}",
                taskId, userId, runId, handoffHash, duplicate, canonicalBytes.length);
        return toWriteData(existing, duplicate);
    }

    // ==================================================================
    // 读取 latest
    // ==================================================================

    /**
     * 读取该用户该任务最新一条交接契约。
     *
     * @param runId 可选；提供时只在该 run 内取最新，缺省取任务全部 run 最新
     * @throws BusinessException 40001 参数/读取超限；40401 任务不属于该用户或无交接记录
     */
    public CallbackTaskHandoffData latest(long taskId, Long userId, String runId) {
        if (userId == null) {
            throw badRequest("user_id 不能为空");
        }
        requireOwnedTask(taskId, userId);

        String runFilter = blankToNull(runId);
        HandoffRow row = repository.findLatest(taskId, userId, runFilter);
        if (row == null) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        String payloadJson = row.payloadJson();
        int bytes = payloadJson == null ? 0 : payloadJson.getBytes(StandardCharsets.UTF_8).length;
        if (bytes > MAX_PAYLOAD_BYTES) {
            throw badRequest("payload_json 超过 " + MAX_PAYLOAD_BYTES + " 字节读取上限");
        }
        log.info("handoff 读取：task_id={} user_id={} run_id={} handoff_hash={} bytes={}",
                taskId, userId, runFilter, row.handoffHash(), bytes);
        return toData(row);
    }

    // ==================================================================
    // 内部辅助
    // ==================================================================

    private void requireOwnedTask(long taskId, long userId) {
        TaskOwnership ownership = repository.findTaskOwnership(taskId);
        if (ownership == null || ownership.deleted() || ownership.userId() != userId) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
    }

    private static long requirePayloadLong(Map<String, Object> payload, String field, String message) {
        Object raw = payload.get(field);
        if (raw == null) {
            throw badRequest(message + "（缺少 " + field + "）");
        }
        if (raw instanceof Number number) {
            if (number instanceof Double || number instanceof Float) {
                double value = number.doubleValue();
                if (!Double.isFinite(value) || value != Math.rint(value)) {
                    throw badRequest(message);
                }
                return (long) value;
            }
            return number.longValue();
        }
        throw badRequest(message);
    }

    private static String optionalPayloadString(Map<String, Object> payload, String field) {
        Object raw = payload.get(field);
        if (raw == null) {
            return null;
        }
        if (raw instanceof String text) {
            return blankToNull(text);
        }
        throw badRequest("payload_json." + field + " 必须为字符串");
    }

    /** 缺省/超长按空串落库，不落 NULL（避免唯一键因 NULL 失效）。 */
    private static String normalizeStoredId(String value, int maxLength, String field) {
        String normalized = blankToNull(value);
        if (normalized == null) {
            return "";
        }
        if (normalized.length() > maxLength) {
            log.warn("handoff {} 超长（{} > {}），按空串落库", field, normalized.length(), maxLength);
            return "";
        }
        return normalized;
    }

    private static String blankToNull(String value) {
        return value == null || value.isBlank() ? null : value;
    }

    private static BusinessException badRequest(String message) {
        return new BusinessException(ResultCode.PARAM_INVALID, message);
    }

    private static String sha256Hex(byte[] bytes) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(bytes);
            StringBuilder hex = new StringBuilder(digest.length * 2);
            for (byte value : digest) {
                hex.append(Character.forDigit((value >> 4) & 0xF, 16));
                hex.append(Character.forDigit(value & 0xF, 16));
            }
            return hex.toString();
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("JVM 不支持 SHA-256", ex);
        }
    }

    private CallbackTaskHandoffWriteData toWriteData(HandoffRow row, boolean duplicate) {
        CallbackTaskHandoffWriteData data = new CallbackTaskHandoffWriteData();
        fill(data, row);
        data.setDuplicate(duplicate);
        return data;
    }

    private CallbackTaskHandoffData toData(HandoffRow row) {
        CallbackTaskHandoffData data = new CallbackTaskHandoffData();
        fill(data, row);
        return data;
    }

    private void fill(CallbackTaskHandoffData data, HandoffRow row) {
        data.setId(row.id());
        data.setTaskId(row.taskId());
        data.setUserId(row.userId());
        data.setRunId(row.runId());
        data.setSessionId(row.sessionId());
        data.setContractVersion(row.contractVersion());
        data.setHandoffHash(row.handoffHash());
        data.setPayloadJson(readPayload(row.payloadJson()));
        data.setCreatedAt(row.createdAt());
    }

    private Map<String, Object> readPayload(String payloadJson) {
        try {
            return objectMapper.readValue(payloadJson, PAYLOAD_TYPE);
        } catch (RuntimeException ex) {
            throw new IllegalStateException("task_handoffs.payload_json 无法解析为 JSON 对象", ex);
        }
    }
}

package com.verbot.handoff.support;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Canonical JSON 与 handoff_hash 的跨语言对拍（CLC-R1 / H1）。
 *
 * <p>golden 向量由 {@code py -3.14} 在只读参考实现
 * {@code .worktrees/r1c1/ai-python/app/context/handoff.py} 上生成：
 * {@code json.dumps(..., ensure_ascii=False, sort_keys=True, separators=(",", ":"))}。
 * Java 实现必须逐字节一致（含中文、emoji、控制字符转义与浮点形态）。</p>
 */
class CanonicalJsonTest {

    private static final ObjectMapper MAPPER = new ObjectMapper();

    /** v1：03 §4.1 全字段示例（与 Python 测试 fixture 同源）。 */
    private static final String V1_CANONICAL = "{\"acceptance\":[\"recipe hash 稳定\",\"handoff 有界\"],"
            + "\"contract_version\":1,\"created_at\":\"2026-12-02T10:00:00Z\","
            + "\"debt\":{\"open_omissions\":2,\"ratio\":0.25,\"recipe_hash\":\""
            + "a".repeat(64) + "\"},"
            + "\"done\":[{\"evidence_ref\":\"task_step:1\",\"key\":\"step1\",\"summary\":\"写 recipe.py\"}],"
            + "\"goal\":\"实现 CLC-R1-C1 纯模块\","
            + "\"hard_constraints\":[\"不修改 orchestrator\",\"不写数据库\"],"
            + "\"next_action\":\"运行定向 pytest\","
            + "\"refuted\":[{\"claim\":\"可以直接写库\",\"evidence_ref\":\"report:CLC-R1-C1\","
            + "\"reason\":\"W0-B 尚未冻结，本轮只做纯模块\"}],"
            + "\"run_id\":\"11111111-1111-4111-8111-111111111111\",\"session_id\":\"sess-1\","
            + "\"source_refs\":[\"tool_result_events#12\",\"task_step:1\",\"output:3\"],"
            + "\"stage\":\"waiting_input\",\"task_id\":1001,"
            + "\"undone\":[{\"evidence_ref\":null,\"key\":\"step2\",\"summary\":\"写测试\"}]}";

    private static final String V1_HASH =
            "53a1bbf8b848795d68f220fa7e31507d7555e2602746de3ffed4e11b2ede2f3b";

    /** v2：空集合 + 默认 debt + 带时区 created_at。 */
    private static final String V2_CANONICAL = "{\"acceptance\":[],\"contract_version\":1,"
            + "\"created_at\":\"2026-12-02T11:22:33+08:00\","
            + "\"debt\":{\"open_omissions\":0,\"ratio\":0.0,\"recipe_hash\":\"\"},"
            + "\"done\":[],\"goal\":\"最小契约：空集合与默认 debt\",\"hard_constraints\":[],"
            + "\"next_action\":\"\",\"refuted\":[],\"run_id\":\"\",\"session_id\":\"\","
            + "\"source_refs\":[],\"stage\":\"done\",\"task_id\":2002,\"undone\":[]}";

    private static final String V2_HASH =
            "c1886a0594600b27c19878cbd95017f2ad727ea33df16cbec2b007553e7f5acb";

    /** v3：引号/反斜杠/换行/制表/控制字符/emoji/float 1.0。 */
    private static final String V3_CANONICAL = "{\"acceptance\":[\"tab\\tand /slash/ and 中文\"],"
            + "\"contract_version\":1,\"created_at\":\"2026-12-02T03:04:05.123456Z\","
            + "\"debt\":{\"open_omissions\":0,\"ratio\":1.0,\"recipe_hash\":\"\"},"
            + "\"done\":[],\"goal\":\"含引号\\\"与反斜杠\\\\以及换行\\n和制表\\t与控制\\u0001\","
            + "\"hard_constraints\":[],\"next_action\":\"\",\"refuted\":[],"
            + "\"run_id\":\"22222222-2222-4222-8222-222222222222\","
            + "\"session_id\":\"会话-😀\",\"source_refs\":[\"output:9\"],"
            + "\"stage\":\"executing\",\"task_id\":3003,"
            + "\"undone\":[{\"evidence_ref\":null,\"key\":\"k1\",\"summary\":\"待办：含 é 中\"}]}";

    private static final String V3_HASH =
            "4a0881a04198f20cb0a3dbde7adc936f34172a3b7c5c1b331f2e305d37365fab";

    @Test
    @DisplayName("golden v1：canonical 文本与 sha256 与 Python 逐字节一致")
    void goldenV1() {
        assertGolden(V1_CANONICAL, V1_HASH);
    }

    @Test
    @DisplayName("golden v2：空集合/默认 debt/带时区时间与 Python 一致")
    void goldenV2() {
        assertGolden(V2_CANONICAL, V2_HASH);
    }

    @Test
    @DisplayName("golden v3：引号/反斜杠/控制字符/emoji/float 与 Python 一致")
    void goldenV3() {
        assertGolden(V3_CANONICAL, V3_HASH);
    }

    @Test
    @DisplayName("golden probe：大小写键排序、null/true、1.0 与 1.5")
    void goldenProbe() {
        Map<String, Object> probe = MAPPER.readValue(
                "{\"b\":1.0,\"a\":\"中文\",\"c\":[true,null,1.5],"
                        + "\"d\":{\"z\":\"\\\"\\\\\\n\\t\\u0001\",\"A\":\"é\"}}",
                Map.class);
        assertEquals("{\"a\":\"中文\",\"b\":1.0,\"c\":[true,null,1.5],"
                        + "\"d\":{\"A\":\"é\",\"z\":\"\\\"\\\\\\n\\t\\u0001\"}}",
                CanonicalJson.canonicalize(probe));
    }

    @Test
    @DisplayName("数字不使用科学计数法：1e-7 → 0.0000001")
    void numberNeverUsesScientificNotation() {
        Map<String, Object> payload = MAPPER.readValue("{\"x\":1e-7}", Map.class);
        assertEquals("{\"x\":0.0000001}", CanonicalJson.canonicalize(payload));
    }

    @Test
    @DisplayName("非 ASCII 不转义；<0x20 控制字符用 \\u00xx 小写；DEL 不转义")
    void escapingMatchesPythonEnsureAsciiFalse() {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("ctl", "\u001f\u007f");
        assertEquals("{\"ctl\":\"\\u001f\u007f\"}", CanonicalJson.canonicalize(payload));
    }

    @Test
    @DisplayName("键按码点递归排序：A 在 z 前，嵌套同样生效")
    void keysSortedByCodePointRecursively() {
        Map<String, Object> nested = new LinkedHashMap<>();
        nested.put("z", 1);
        nested.put("A", 2);
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("z", nested);
        payload.put("A", List.of("x", "y"));
        assertEquals("{\"A\":[\"x\",\"y\"],\"z\":{\"A\":2,\"z\":1}}",
                CanonicalJson.canonicalize(payload));
    }

    @Test
    @DisplayName("不支持的类型直接拒绝（不隐式序列化 Java 对象）")
    void unsupportedTypeRejected() {
        assertThrows(IllegalArgumentException.class,
                () -> CanonicalJson.canonicalize(new Object()));
    }

    private static void assertGolden(String canonical, String expectedHash) {
        Map<String, Object> parsed = MAPPER.readValue(canonical, Map.class);
        assertEquals(canonical, CanonicalJson.canonicalize(parsed));
        assertEquals(expectedHash, sha256Hex(canonical));
        assertTrue(canonical.getBytes(StandardCharsets.UTF_8).length <= 16384);
    }

    private static String sha256Hex(String text) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder(digest.length * 2);
            for (byte value : digest) {
                hex.append(Character.forDigit((value >> 4) & 0xF, 16));
                hex.append(Character.forDigit(value & 0xF, 16));
            }
            return hex.toString();
        } catch (Exception ex) {
            throw new IllegalStateException(ex);
        }
    }
}

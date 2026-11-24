package com.verbot.testsupport;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.HashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * V2-A5 V-1：RealDb 测试库名 guard 单测（不连库）。
 *
 * <p>固定口径：默认 {@code verbot_test}；只允许 {@code verbot_test} 或 {@code _test}
 * 后缀；{@code verbot} 及任何非测试库必须 refuse；{@code MYSQL_DATABASE} 不参与解析。</p>
 */
class RealDbTestSupportTest {

    @Test
    @DisplayName("默认库固定 verbot_test；不读取 MYSQL_DATABASE")
    void defaultDatabaseIsTestDb() {
        Map<String, String> env = new HashMap<>();
        env.put("MYSQL_DATABASE", "verbot");
        assertEquals("verbot_test", RealDbTestSupport.resolveDatabase(env));
    }

    @Test
    @DisplayName("显式 _test 后缀库允许（CI 隔离库）")
    void explicitTestSuffixAllowed() {
        Map<String, String> env = Map.of("VERBOT_TEST_MYSQL_DATABASE", "verbot_ci_test");
        assertEquals("verbot_ci_test", RealDbTestSupport.resolveDatabase(env));
    }

    @Test
    @DisplayName("verbot 必须被 guard 拒绝")
    void devDatabaseRefused() {
        Map<String, String> env = Map.of("VERBOT_TEST_MYSQL_DATABASE", "verbot");
        IllegalArgumentException ex = assertThrows(IllegalArgumentException.class,
                () -> RealDbTestSupport.resolveDatabase(env));
        assertTrue(ex.getMessage().contains("拒绝"));
    }

    @Test
    @DisplayName("非 _test 库（含大小写变体）一律拒绝")
    void nonTestDatabaseRefused() {
        for (String database : new String[]{"verbot_prod", "mysql", "test"}) {
            Map<String, String> env = Map.of("VERBOT_TEST_MYSQL_DATABASE", database);
            assertThrows(IllegalArgumentException.class,
                    () -> RealDbTestSupport.resolveDatabase(env), database + " 必须被拒绝");
        }
    }

    @Test
    @DisplayName("小写 verbot 大小写变体也拒绝")
    void devDatabaseCaseVariantRefused() {
        Map<String, String> env = Map.of("VERBOT_TEST_MYSQL_DATABASE", "VERBOT");
        assertThrows(IllegalArgumentException.class,
                () -> RealDbTestSupport.resolveDatabase(env));
    }
}
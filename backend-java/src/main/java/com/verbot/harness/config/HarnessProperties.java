package com.verbot.harness.config;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

/**
 * Harness Job 控制面配置（H3A-J）。
 *
 * <p>前缀 {@code verbot.harness}，键集合与 {@code doc/电子规划/ag/design/R-Batch3A-规划.md §3.5}
 * 逐条一致；默认值来自同一节，{@code application.yml} 只做显式登记与 env 覆盖。</p>
 *
 * <p>边界：本类只承载「3A 实际使用」的字段；不新增规划外语义。Python 侧配置为独立 env
 * （{@code HARNESS_*}），两边通过契约对齐，不共享本类。</p>
 */
@Component
@ConfigurationProperties(prefix = "verbot.harness")
public class HarnessProperties {

    private Jobs jobs = new Jobs();

    private Output output = new Output();

    public Jobs getJobs() {
        return jobs;
    }

    public void setJobs(Jobs jobs) {
        this.jobs = jobs;
    }

    public Output getOutput() {
        return output;
    }

    public void setOutput(Output output) {
        this.output = output;
    }

    /** {@code verbot.harness.jobs.*}：开关/租约/超时/配额。 */
    public static class Jobs {

        /** 总开关：false 时创建 Job 503（fail-closed）、租约清扫不跑（回滚口径）。 */
        private boolean enabled = false;

        /** 租约秒数（心跳续约窗口）。 */
        private int leaseSeconds = 30;

        /** Python 心跳间隔（秒），仅登记供联调核对；Java 不主动探测。 */
        private int heartbeatSeconds = 5;

        /** 未指定时的后台超时秒数。 */
        private int defaultTimeoutSeconds = 900;

        /** 后台超时硬上限（秒），创建时钳制。 */
        private int maxTimeoutSeconds = 3600;

        /** 全局 running+cancel_requested 上限。 */
        private int maxConcurrent = 8;

        /** 单用户 running+cancel_requested 上限。 */
        private int maxConcurrentPerUser = 2;

        /** 单 run 的 running+cancel_requested 上限。 */
        private int maxConcurrentPerRun = 2;

        /** 单用户 queued 上限（创建时拒绝，防队列洪水）。 */
        private int maxQueuedPerUser = 20;

        /**
         * Task stop 后等待该 run 的 Job 全部进入终态的最长秒数（H3B-J）。
         * 0 表示不等待；超时只写 {@code stop_error=harness_jobs_not_confirmed}，
         * 不改变 Task 收口语义。
         */
        private int stopWaitSeconds = 5;

        public boolean isEnabled() {
            return enabled;
        }

        public void setEnabled(boolean enabled) {
            this.enabled = enabled;
        }

        public int getLeaseSeconds() {
            return leaseSeconds;
        }

        public void setLeaseSeconds(int leaseSeconds) {
            this.leaseSeconds = leaseSeconds;
        }

        public int getHeartbeatSeconds() {
            return heartbeatSeconds;
        }

        public void setHeartbeatSeconds(int heartbeatSeconds) {
            this.heartbeatSeconds = heartbeatSeconds;
        }

        public int getDefaultTimeoutSeconds() {
            return defaultTimeoutSeconds;
        }

        public void setDefaultTimeoutSeconds(int defaultTimeoutSeconds) {
            this.defaultTimeoutSeconds = defaultTimeoutSeconds;
        }

        public int getMaxTimeoutSeconds() {
            return maxTimeoutSeconds;
        }

        public void setMaxTimeoutSeconds(int maxTimeoutSeconds) {
            this.maxTimeoutSeconds = maxTimeoutSeconds;
        }

        public int getMaxConcurrent() {
            return maxConcurrent;
        }

        public void setMaxConcurrent(int maxConcurrent) {
            this.maxConcurrent = maxConcurrent;
        }

        public int getMaxConcurrentPerUser() {
            return maxConcurrentPerUser;
        }

        public void setMaxConcurrentPerUser(int maxConcurrentPerUser) {
            this.maxConcurrentPerUser = maxConcurrentPerUser;
        }

        public int getMaxConcurrentPerRun() {
            return maxConcurrentPerRun;
        }

        public void setMaxConcurrentPerRun(int maxConcurrentPerRun) {
            this.maxConcurrentPerRun = maxConcurrentPerRun;
        }

        public int getMaxQueuedPerUser() {
            return maxQueuedPerUser;
        }

        public void setMaxQueuedPerUser(int maxQueuedPerUser) {
            this.maxQueuedPerUser = maxQueuedPerUser;
        }

        public int getStopWaitSeconds() {
            return stopWaitSeconds;
        }

        public void setStopWaitSeconds(int stopWaitSeconds) {
            this.stopWaitSeconds = stopWaitSeconds;
        }
    }

    /** {@code verbot.harness.output.*}：共享 spool 与输出游标上限。 */
    public static class Output {

        /** spool 根目录（Java 与 Python 必须指向同一目录；相对路径按进程工作目录解析）。 */
        private String spoolDir = "../.run/harness-spool";

        /** 单流配额（字节）：Python 截断依据，Java 只登记。 */
        private long maxBytesPerStream = 10485760L;

        /** 单 Job 配额（字节）：Python 截断依据，Java 只登记。 */
        private long maxBytesPerJob = 20971520L;

        /** 公共输出 API 单次返回上限（字节），硬上限 65536。 */
        private int maxApiBytes = 65536;

        /** 输出保留小时数：结果落库时写 output_retention_until（3B 清理）。 */
        private int retentionHours = 24;

        /** spool 到期清理总开关（H3B-J）：false 时不注册清理调度，文件与 spool_ref 均保留。 */
        private boolean cleanupEnabled = true;

        /** spool 清理扫描间隔（毫秒），同时作为首轮延迟。 */
        private long cleanupIntervalMs = 600000L;

        public String getSpoolDir() {
            return spoolDir;
        }

        public void setSpoolDir(String spoolDir) {
            this.spoolDir = spoolDir;
        }

        public long getMaxBytesPerStream() {
            return maxBytesPerStream;
        }

        public void setMaxBytesPerStream(long maxBytesPerStream) {
            this.maxBytesPerStream = maxBytesPerStream;
        }

        public long getMaxBytesPerJob() {
            return maxBytesPerJob;
        }

        public void setMaxBytesPerJob(long maxBytesPerJob) {
            this.maxBytesPerJob = maxBytesPerJob;
        }

        public int getMaxApiBytes() {
            return maxApiBytes;
        }

        public void setMaxApiBytes(int maxApiBytes) {
            this.maxApiBytes = maxApiBytes;
        }

        public int getRetentionHours() {
            return retentionHours;
        }

        public void setRetentionHours(int retentionHours) {
            this.retentionHours = retentionHours;
        }

        public boolean isCleanupEnabled() {
            return cleanupEnabled;
        }

        public void setCleanupEnabled(boolean cleanupEnabled) {
            this.cleanupEnabled = cleanupEnabled;
        }

        public long getCleanupIntervalMs() {
            return cleanupIntervalMs;
        }

        public void setCleanupIntervalMs(long cleanupIntervalMs) {
            this.cleanupIntervalMs = cleanupIntervalMs;
        }
    }
}
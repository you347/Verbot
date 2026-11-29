package com.verbot.autonomy.goal.config;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

/**
 * Autonomy Kernel 配置（K-J1；前缀 {@code verbot.autonomy}）。
 *
 * <p>键集合与 {@code doc/电子规划/ag/design/R-Batch4-AA-Kernel-规划.md §5}、
 * {@code contracts/openapi/java-api.yaml} autonomy 段落一致；{@code application.yml}
 * 只做显式登记与 env 覆盖，默认值来自规划 §5。</p>
 *
 * <p><b>边界</b>：{@code enabled}/{@code scheduler.enabled} 只控制调度与自主执行
 * （K-S），<b>不阻止</b>用户目标 CRUD（K-J1 契约明确要求）；目标上限只约束
 * {@code status=active} 的数量。inbox/outbox/dnd 键由 K-J2/K-S 消费，本卡只登记。</p>
 *
 * <p>放置在 {@code autonomy/goal} 包内是因为 K-J1 的写权限只覆盖该包；K-J2/K-S
 * 直接注入本类，不重复定义同名前缀（Spring 同一前缀多处绑定会互相覆盖）。</p>
 */
@Component
@ConfigurationProperties(prefix = "verbot.autonomy")
public class AutonomyProperties {

    /** 自主能力总开关：false 只关闭调度/执行，用户 CRUD 仍可用。 */
    private boolean enabled = false;

    private Scheduler scheduler = new Scheduler();

    private Goals goals = new Goals();

    private Inbox inbox = new Inbox();

    private Outbox outbox = new Outbox();

    private Dnd dnd = new Dnd();

    private Execution execution = new Execution();

    private Loop loop = new Loop();

    private Trigger trigger = new Trigger();

    public boolean isEnabled() {
        return enabled;
    }

    public void setEnabled(boolean enabled) {
        this.enabled = enabled;
    }

    public Scheduler getScheduler() {
        return scheduler;
    }

    public void setScheduler(Scheduler scheduler) {
        this.scheduler = scheduler;
    }

    public Goals getGoals() {
        return goals;
    }

    public void setGoals(Goals goals) {
        this.goals = goals;
    }

    public Inbox getInbox() {
        return inbox;
    }

    public void setInbox(Inbox inbox) {
        this.inbox = inbox;
    }

    public Outbox getOutbox() {
        return outbox;
    }

    public void setOutbox(Outbox outbox) {
        this.outbox = outbox;
    }

    public Dnd getDnd() {
        return dnd;
    }

    public void setDnd(Dnd dnd) {
        this.dnd = dnd;
    }

    public Execution getExecution() {
        return execution;
    }

    public void setExecution(Execution execution) {
        this.execution = execution;
    }

    public Loop getLoop() {
        return loop;
    }

    public void setLoop(Loop loop) {
        this.loop = loop;
    }

    public Trigger getTrigger() {
        return trigger;
    }

    public void setTrigger(Trigger trigger) {
        this.trigger = trigger;
    }

    /** {@code verbot.autonomy.scheduler.*}：K-S 调度器开关（默认关）。 */
    public static class Scheduler {

        private boolean enabled = false;

        public boolean isEnabled() {
            return enabled;
        }

        public void setEnabled(boolean enabled) {
            this.enabled = enabled;
        }
    }

    /** {@code verbot.autonomy.goals.*}：目标级限制。 */
    public static class Goals {

        /** 单用户 active 目标上限（默认 5）；超限创建 409 AUTONOMY_GOAL_LIMIT_EXCEEDED。 */
        private int maxActivePerUser = 5;

        public int getMaxActivePerUser() {
            return maxActivePerUser;
        }

        public void setMaxActivePerUser(int maxActivePerUser) {
            this.maxActivePerUser = maxActivePerUser;
        }
    }

    /** {@code verbot.autonomy.inbox.*}：K-J2 收件箱租约参数。 */
    public static class Inbox {

        private int claimLimit = 20;

        private int leaseSeconds = 60;

        public int getClaimLimit() {
            return claimLimit;
        }

        public void setClaimLimit(int claimLimit) {
            this.claimLimit = claimLimit;
        }

        public int getLeaseSeconds() {
            return leaseSeconds;
        }

        public void setLeaseSeconds(int leaseSeconds) {
            this.leaseSeconds = leaseSeconds;
        }
    }

    /** {@code verbot.autonomy.outbox.*}：K-J2 投递重试参数。 */
    public static class Outbox {

        private int maxAttempts = 3;

        public int getMaxAttempts() {
            return maxAttempts;
        }

        public void setMaxAttempts(int maxAttempts) {
            this.maxAttempts = maxAttempts;
        }
    }

    /** {@code verbot.autonomy.dnd.*}：免打扰窗口（默认 22:00–08:00）。 */
    public static class Dnd {

        private String start = "22:00";

        private String end = "08:00";

        public String getStart() {
            return start;
        }

        public void setStart(String start) {
            this.start = start;
        }

        public String getEnd() {
            return end;
        }

        public void setEnd(String end) {
            this.end = end;
        }
    }

    /**
     * {@code verbot.autonomy.execution.*}：调度器 EXECUTE → 真实任务（K2-TRIGGER）。
     * 默认 false：EXECUTE 降级 PROPOSE，不创建任务。
     */
    public static class Execution {

        private boolean enabled = false;

        public boolean isEnabled() {
            return enabled;
        }

        public void setEnabled(boolean enabled) {
            this.enabled = enabled;
        }
    }

    /**
     * {@code verbot.autonomy.loop.*}：K2-LOOP 有界自动续跑，默认关闭。
     */
    public static class Loop {
        private boolean enabled = false;
        private int maxAutoContinuations = 3;
        private int noProgressLimit = 2;
        private int minIntervalMinutes = 5;
        private int maxIntervalMinutes = 15;

        public boolean isEnabled() { return enabled; }
        public void setEnabled(boolean enabled) { this.enabled = enabled; }
        public int getMaxAutoContinuations() { return maxAutoContinuations; }
        public void setMaxAutoContinuations(int value) { this.maxAutoContinuations = value; }
        public int getNoProgressLimit() { return noProgressLimit; }
        public void setNoProgressLimit(int value) { this.noProgressLimit = value; }
        public int getMinIntervalMinutes() { return minIntervalMinutes; }
        public void setMinIntervalMinutes(int value) { this.minIntervalMinutes = value; }
        public int getMaxIntervalMinutes() { return maxIntervalMinutes; }
        public void setMaxIntervalMinutes(int value) { this.maxIntervalMinutes = value; }
    }

    /**
     * {@code verbot.autonomy.trigger.*}：任务终态/目标到期触发器的扫描间隔（K2-TRIGGER）。
     * 只在 {@code autonomy.enabled=true} 时生效。
     */
    public static class Trigger {

        private long taskScanMs = 30_000L;

        private long timerScanMs = 30_000L;

        /** 首次延迟：避免与任务派发/启动高峰叠加。 */
        private long initialDelayMs = 45_000L;

        public long getTaskScanMs() {
            return taskScanMs;
        }

        public void setTaskScanMs(long taskScanMs) {
            this.taskScanMs = taskScanMs;
        }

        public long getTimerScanMs() {
            return timerScanMs;
        }

        public void setTimerScanMs(long timerScanMs) {
            this.timerScanMs = timerScanMs;
        }

        public long getInitialDelayMs() {
            return initialDelayMs;
        }

        public void setInitialDelayMs(long initialDelayMs) {
            this.initialDelayMs = initialDelayMs;
        }
    }
}
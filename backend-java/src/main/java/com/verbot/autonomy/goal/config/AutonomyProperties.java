package com.verbot.autonomy.goal.config;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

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

    /** {@code verbot.autonomy.goal.*}：P2-01 自动目标达成 evaluator（默认关闭）。 */
    private Goal goal = new Goal();

    private Inbox inbox = new Inbox();

    private Outbox outbox = new Outbox();

    private Dnd dnd = new Dnd();

    private Execution execution = new Execution();

    private Loop loop = new Loop();

    private Trigger trigger = new Trigger();

    private Resume resume = new Resume();

    /** AA-19：L3 中风险自主执行的灰度放行（默认关闭）。 */
    private L3 l3 = new L3();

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

    public Goal getGoal() {
        return goal;
    }

    public void setGoal(Goal goal) {
        this.goal = goal;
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

    public Resume getResume() {
        return resume;
    }

    public void setResume(Resume resume) {
        this.resume = resume;
    }

    public L3 getL3() {
        return l3;
    }

    public void setL3(L3 l3) {
        this.l3 = l3;
    }

    /**
     * {@code verbot.autonomy.l3.*}：AA-19 L3 灰度白名单。
     *
     * <p>只影响 evaluator 已判定为 L3 中风险 EXECUTE 的事件；L2 低风险与高风险审批路径不变。
     * 默认关闭，且用户/目标/工具任一非空白名单均不匹配即降级 PROPOSE。</p>
     */
    public static class L3 {

        private boolean enabled = false;

        /** true=影子：只记录“本可放行”，仍降级 PROPOSE，绝不建任务。 */
        private boolean shadow = false;

        private List<Long> allowedUsers = new ArrayList<>();

        private List<Long> allowedGoals = new ArrayList<>();

        private List<String> allowedTools = new ArrayList<>();

        /** 连续启动失败达到该值自动回滚（0 = 关闭自动回滚）。 */
        private int maxConsecutiveLaunchFailures = 3;

        private OnlineEval onlineEval = new OnlineEval();

        public boolean isEnabled() {
            return enabled;
        }

        public void setEnabled(boolean enabled) {
            this.enabled = enabled;
        }

        public boolean isShadow() {
            return shadow;
        }

        public void setShadow(boolean shadow) {
            this.shadow = shadow;
        }

        public List<Long> getAllowedUsers() {
            return allowedUsers;
        }

        public void setAllowedUsers(List<Long> allowedUsers) {
            this.allowedUsers = allowedUsers == null ? new ArrayList<>() : allowedUsers;
        }

        public List<Long> getAllowedGoals() {
            return allowedGoals;
        }

        public void setAllowedGoals(List<Long> allowedGoals) {
            this.allowedGoals = allowedGoals == null ? new ArrayList<>() : allowedGoals;
        }

        public List<String> getAllowedTools() {
            return allowedTools;
        }

        public void setAllowedTools(List<String> allowedTools) {
            this.allowedTools = allowedTools == null ? new ArrayList<>() : allowedTools;
        }

        public int getMaxConsecutiveLaunchFailures() {
            return maxConsecutiveLaunchFailures;
        }

        public void setMaxConsecutiveLaunchFailures(int maxConsecutiveLaunchFailures) {
            this.maxConsecutiveLaunchFailures = maxConsecutiveLaunchFailures;
        }

        public OnlineEval getOnlineEval() {
            return onlineEval;
        }

        public void setOnlineEval(OnlineEval onlineEval) {
            this.onlineEval = onlineEval;
        }

        /** {@code verbot.autonomy.l3.online-eval.*}：近窗口 L3 运行的质量/时延/成本越界回滚。 */
        public static class OnlineEval {

            private boolean enabled = true;
            private int windowMinutes = 60;
            private int minSamples = 5;
            private double maxFailureRate = 0.5;
            private int maxAvgLatencySeconds = 600;
            private int maxAvgTokens = 100000;
            private long scanIntervalMs = 300000;

            public boolean isEnabled() { return enabled; }
            public void setEnabled(boolean enabled) { this.enabled = enabled; }
            public int getWindowMinutes() { return windowMinutes; }
            public void setWindowMinutes(int value) { this.windowMinutes = value; }
            public int getMinSamples() { return minSamples; }
            public void setMinSamples(int value) { this.minSamples = value; }
            public double getMaxFailureRate() { return maxFailureRate; }
            public void setMaxFailureRate(double value) { this.maxFailureRate = value; }
            public int getMaxAvgLatencySeconds() { return maxAvgLatencySeconds; }
            public void setMaxAvgLatencySeconds(int value) { this.maxAvgLatencySeconds = value; }
            public int getMaxAvgTokens() { return maxAvgTokens; }
            public void setMaxAvgTokens(int value) { this.maxAvgTokens = value; }
            public long getScanIntervalMs() { return scanIntervalMs; }
            public void setScanIntervalMs(long value) { this.scanIntervalMs = value; }
        }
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

    /**
     * {@code verbot.autonomy.goal.*}：P2-01 自动目标达成 evaluator。
     *
     * <p><b>默认关闭</b>：{@code achieved-evaluator.enabled=false} 时扫描入口不加载目标/run，
     * 也不调用目标服务，行为与 P2-01 之前完全一致。</p>
     *
     * <p>与 {@link Goals}（{@code verbot.autonomy.goals.*}，目标数量上限）是不同前缀，
     * 不要合并：本类只承载单目标级别的达成判定参数。</p>
     */
    public static class Goal {

        private AchievedEvaluator achievedEvaluator = new AchievedEvaluator();

        public AchievedEvaluator getAchievedEvaluator() {
            return achievedEvaluator;
        }

        public void setAchievedEvaluator(AchievedEvaluator achievedEvaluator) {
            this.achievedEvaluator = achievedEvaluator;
        }

        /**
         * {@code verbot.autonomy.goal.achieved-evaluator.*}：结构化证据达成 evaluator。
         *
         * <p>只读取 {@code task_runs}（state/ended_reason/report_summary/ended_at）与
         * {@code agent_goals.success_criteria}；不读取任何模型自述/聊天文本。</p>
         */
        public static class AchievedEvaluator {

            /** 总开关；false 时零扫描、零写入。 */
            private boolean enabled = false;

            /** 结果摘要最小有效字符数（trim 后）；1 = 非空即可。 */
            private int minReportChars = 1;

            /** run 结束时间的新鲜度上限（分钟）；超过即视为陈旧 run。 */
            private int maxRunAgeMinutes = 120;

            public boolean isEnabled() {
                return enabled;
            }

            public void setEnabled(boolean enabled) {
                this.enabled = enabled;
            }

            public int getMinReportChars() {
                return minReportChars;
            }

            public void setMinReportChars(int minReportChars) {
                this.minReportChars = minReportChars;
            }

            public int getMaxRunAgeMinutes() {
                return maxRunAgeMinutes;
            }

            public void setMaxRunAgeMinutes(int maxRunAgeMinutes) {
                this.maxRunAgeMinutes = maxRunAgeMinutes;
            }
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

    /**
     * {@code verbot.autonomy.outbox.*}：K-J2 投递重试参数（K-01 起退避也可配）。
     *
     * <p>只影响 Java 侧 failed/backoff/dead 判定；渠道分流在 Python 投递器
     * （一个 channel 一个 sender），此处不重复渠道语义。</p>
     */
    public static class Outbox {

        /** 单条消息最大投递尝试次数，达到即置 dead（死信不自动重投）。 */
        private int maxAttempts = 3;

        /**
         * 按渠道覆盖 {@link #maxAttempts}（key=channel，value=该渠道上限）。
         * 未列出的渠道回退全局 {@code max-attempts}；空 map = 所有渠道同值。
         */
        private Map<String, Integer> channelMaxAttempts = new LinkedHashMap<>();

        /** 指数退避基数秒（attempts=1 → base，之后翻倍）。 */
        private long retryBaseSeconds = 30L;

        /** 退避上限秒（封顶，避免无限增长）。 */
        private long retryMaxSeconds = 3600L;

        public int getMaxAttempts() {
            return maxAttempts;
        }

        public void setMaxAttempts(int maxAttempts) {
            this.maxAttempts = maxAttempts;
        }

        public Map<String, Integer> getChannelMaxAttempts() {
            return channelMaxAttempts;
        }

        public void setChannelMaxAttempts(Map<String, Integer> channelMaxAttempts) {
            this.channelMaxAttempts = channelMaxAttempts == null
                    ? new LinkedHashMap<>() : channelMaxAttempts;
        }

        /**
         * 指定渠道的最大投递尝试次数（至少 1）。
         *
         * <p>渠道名大小写/空白不敏感；未配置时回退全局值。</p>
         */
        public int maxAttemptsFor(String channel) {
            String key = channel == null ? "" : channel.trim().toLowerCase();
            Integer override = key.isEmpty() ? null : channelMaxAttempts.get(key);
            return Math.max(1, override == null ? maxAttempts : override);
        }

        public long getRetryBaseSeconds() {
            return retryBaseSeconds;
        }

        public void setRetryBaseSeconds(long retryBaseSeconds) {
            this.retryBaseSeconds = retryBaseSeconds;
        }

        public long getRetryMaxSeconds() {
            return retryMaxSeconds;
        }

        public void setRetryMaxSeconds(long retryMaxSeconds) {
            this.retryMaxSeconds = retryMaxSeconds;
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

        /** true=全局影子：所有 EXECUTE 只生成提案/指标，绝不建任务（零 LLM 消耗）。 */
        private boolean shadow = false;

        public boolean isEnabled() {
            return enabled;
        }

        public void setEnabled(boolean enabled) {
            this.enabled = enabled;
        }

        public boolean isShadow() {
            return shadow;
        }

        public void setShadow(boolean shadow) {
            this.shadow = shadow;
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
     * {@code verbot.autonomy.resume.*}：resume-all 不补跑窗口（K-02）。
     *
     * <p>恢复时若目标 {@code next_action_at} 已过期，推到 {@code now + grace-minutes}，
     * 让“恢复”不等于“立刻补跑暂停期间错过的执行”；0 表示不推迟（仍不重放历史事件，
     * 因为暂停期间的事件已被调度器 DROP）。</p>
     */
    public static class Resume {

        private int graceMinutes = 5;

        public int getGraceMinutes() {
            return graceMinutes;
        }

        public void setGraceMinutes(int graceMinutes) {
            this.graceMinutes = graceMinutes;
        }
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
package com.verbot.event.service;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Canonical 事件类型 registry（WB-3b · AG-6 D9）。
 *
 * <p><b>契约真源</b>：{@code contracts/events/canonical-events.yaml}。本类用常量/枚举
 * 复刻同一份目录，<b>运行时不在线解析 YAML</b>（避免启动依赖/解析失败）；对拍由
 * {@code EventRegistryContractTest} 读取 YAML 逐条比较保证。</p>
 *
 * <p><b>关键级别</b>（WB-3a D5）：同一事件类型只允许一个生产者；{@code critical=true}
 * 的事件必须同事务 fail-closed，{@code critical=false} 只允许显式 {@code mode=best_effort}。</p>
 *
 * <p>登记类型分三种状态：{@code IMPLEMENTED}（WB-3b Java 已写入）、{@code PLANNED}
 * （契约已登记，WB-3c/WB-3d 实现）。ingest 端点接受两种状态，未登记类型一律 400。</p>
 */
public final class EventRegistry {

    /** 当前 canonical schema 主版本：新事件从 1 起；0 保留给 legacy/回填行。 */
    public static final int SCHEMA_VERSION = 1;

    /** 事件类型最长 32 字符（task_events.event_type 保持 VARCHAR(32)，WB-3a 不建议加宽）。 */
    public static final int EVENT_TYPE_MAX_CHARS = 32;

    /** 生产者：同一事件类型只允许一个。 */
    public enum Producer {
        JAVA("java"),
        PYTHON("python");

        private final String code;

        Producer(String code) {
            this.code = code;
        }

        public String code() {
            return code;
        }
    }

    /** 实现状态：implemented=已写入；planned=契约已登记待实现。 */
    public enum Status {
        IMPLEMENTED("implemented"),
        PLANNED("planned");

        private final String code;

        Status(String code) {
            this.code = code;
        }

        public String code() {
            return code;
        }
    }

    /**
     * 一条事件类型定义。
     *
     * @param name            实际落库的 {@code task_events.event_type} 字符串
     * @param producer        生产者（java/python）
     * @param critical        true=关键事件（同事务 fail-closed）
     * @param status          实现状态
     * @param semanticKey     稳定幂等键模板；null 表示该事件可重复发生、不分配 event_id
     * @param payloadRequired payload 必填键（入站校验用）
     * @param sensitivity     public/conversation/secret
     */
    public record EventSpec(String name, Producer producer, boolean critical, Status status,
                            String semanticKey, List<String> payloadRequired, String sensitivity) {
    }

    private static final List<EventSpec> CATALOG = List.of(
            // ------------------------- legacy 运营/审计事件（字符串保持不变） -------------------------
            new EventSpec("created", Producer.JAVA, true, Status.IMPLEMENTED,
                    "task:{task_id}:created", List.of(), "public"),
            new EventSpec("queued", Producer.JAVA, true, Status.IMPLEMENTED,
                    null, List.of(), "public"),
            new EventSpec("dispatched", Producer.JAVA, true, Status.IMPLEMENTED,
                    "task:{task_id}:run:{run_id}:dispatched", List.of("attempt_no"), "public"),
            new EventSpec("run_started", Producer.JAVA, true, Status.IMPLEMENTED,
                    "task:{task_id}:run:{run_id}:started", List.of(), "public"),
            new EventSpec("reported", Producer.JAVA, true, Status.IMPLEMENTED,
                    "callback:task_status:{request_id}", List.of("status"), "public"),
            new EventSpec("run_ended", Producer.JAVA, true, Status.IMPLEMENTED,
                    "task:{task_id}:run:{run_id}:ended", List.of("ended_reason"), "public"),
            new EventSpec("report_rejected", Producer.JAVA, true, Status.IMPLEMENTED,
                    null, List.of("reason", "requested_status"), "public"),
            new EventSpec("mandate_revoked", Producer.JAVA, true, Status.IMPLEMENTED,
                    null, List.of(), "public"),
            new EventSpec("mandate_reissued", Producer.JAVA, true, Status.IMPLEMENTED,
                    null, List.of(), "public"),
            new EventSpec("revoked_converged", Producer.JAVA, true, Status.IMPLEMENTED,
                    null, List.of("reason"), "public"),
            new EventSpec("slot_reclaimed", Producer.JAVA, true, Status.IMPLEMENTED,
                    null, List.of(), "public"),

            // ------------------------- Java 业务事件（WB-3b 已实现） -------------------------
            new EventSpec("task_step_started", Producer.JAVA, true, Status.IMPLEMENTED,
                    "callback:task_step:{request_id}", List.of("step_order", "status"), "public"),
            new EventSpec("task_step_finished", Producer.JAVA, true, Status.IMPLEMENTED,
                    "callback:task_step:{request_id}", List.of("step_order", "status"), "public"),
            new EventSpec("message_user_submitted", Producer.JAVA, true, Status.IMPLEMENTED,
                    "message:user:{task_id}:{message_id}",
                    List.of("content_chars", "content_sha256", "content_origin"), "public"),
            new EventSpec("message_assistant_committed", Producer.JAVA, true, Status.IMPLEMENTED,
                    "callback:conversations:{request_id}",
                    List.of("message_id", "content_chars", "content_sha256"), "public"),
            new EventSpec("plan_requested", Producer.JAVA, true, Status.IMPLEMENTED,
                    "plan:{task_id}:{plan_hash}:requested", List.of("step_count"), "public"),
            new EventSpec("tool_result_recorded", Producer.JAVA, true, Status.IMPLEMENTED,
                    "tool_result:{task_id}:{run_id}:{step_order}:{tool_call_id}",
                    List.of("step_order", "tool", "tool_call_id", "status", "ledger_id"), "public"),
            new EventSpec("artifact_created", Producer.JAVA, true, Status.IMPLEMENTED,
                    "artifact:{output_id}", List.of("output_id", "file_name"), "public"),
            new EventSpec("notification_sent", Producer.JAVA, false, Status.IMPLEMENTED,
                    "notification:{notification_id}",
                    List.of("notification_id", "notification_type"), "public"),
            new EventSpec("cost_summarized", Producer.JAVA, false, Status.IMPLEMENTED,
                    "cost:{task_id}:{request_id}",
                    List.of("input_tokens", "output_tokens", "llm_calls", "is_estimated"), "public"),

            // ------------------------- Harness 后台 Job（H3A-J；producer=java） -------------------------
            // payload 只允许短字段：job_id/state/tool/exit_code?/error_code?；正文留在 spool。
            // job_unknown 可重复发生（租约清扫/对账）→ semantic_key=null，event_id 为 NULL。
            new EventSpec("job_queued", Producer.JAVA, false, Status.IMPLEMENTED,
                    "job:{job_id}:queued", List.of("job_id", "state"), "public"),
            new EventSpec("job_started", Producer.JAVA, false, Status.IMPLEMENTED,
                    "job:{job_id}:started", List.of("job_id", "state"), "public"),
            new EventSpec("job_succeeded", Producer.JAVA, true, Status.IMPLEMENTED,
                    "job:{job_id}:succeeded", List.of("job_id", "state"), "public"),
            new EventSpec("job_failed", Producer.JAVA, true, Status.IMPLEMENTED,
                    "job:{job_id}:failed", List.of("job_id", "state"), "public"),
            new EventSpec("job_timed_out", Producer.JAVA, true, Status.IMPLEMENTED,
                    "job:{job_id}:timed_out", List.of("job_id", "state"), "public"),
            new EventSpec("job_cancel_requested", Producer.JAVA, false, Status.IMPLEMENTED,
                    "job:{job_id}:cancel_requested", List.of("job_id", "state"), "public"),
            new EventSpec("job_cancelled", Producer.JAVA, true, Status.IMPLEMENTED,
                    "job:{job_id}:cancelled", List.of("job_id", "state"), "public"),
            new EventSpec("job_cancel_failed", Producer.JAVA, true, Status.IMPLEMENTED,
                    "job:{job_id}:cancel_failed", List.of("job_id", "state"), "public"),
            new EventSpec("job_unknown", Producer.JAVA, false, Status.IMPLEMENTED,
                    null, List.of("job_id", "state"), "public"),
            new EventSpec("job_retry_requested", Producer.JAVA, false, Status.IMPLEMENTED,
                    "job:{job_id}:retry_requested",
                    List.of("job_id", "retry_of_job_id", "retry_depth"), "public"),

            // ------------------------- 工具执行账本（C3-J；producer=java） -------------------------
            // payload 只允许短字段：execution_id/tool/attempt_no/error_class/delay_ms/error_code；
            // 参数/命令/工具结果正文不得进入事件（正文留在 checkpoint / tool_result_events）。
            // tool_retry_scheduled：每次安排重试各发一次，attempt_no 进 semantic_key；
            // tool_execution_unknown：每个 execution 至多一条（unknown 禁止自动重跑，交人工确认）。
            new EventSpec("tool_retry_scheduled", Producer.JAVA, false, Status.IMPLEMENTED,
                    "tool_execution:{execution_id}:retry_scheduled:{attempt_no}",
                    List.of("execution_id", "tool", "attempt_no", "error_class", "delay_ms"),
                    "public"),
            new EventSpec("tool_execution_unknown", Producer.JAVA, true, Status.IMPLEMENTED,
                    "tool_execution:{execution_id}:unknown",
                    List.of("execution_id", "tool", "error_code"), "public"),

            // ------------------------- Autonomy Kernel 事件（K-J1 登记；producer=java） -------------------------
            // 依据 contracts/events/canonical-events.yaml（K-C 冻结，14 个）。payload 只允许
            // id/枚举/版本/计数/短码；正文留在 agent_inbox.payload_json / agent_outbox.body。
            // goal_* 为关键事件（目标状态变化必须同事务 fail-closed）；inbox_received/
            // inbox_deduplicated/outbox_queued/outbox_failed 为非关键（高频，允许 best_effort）。
            // 契约 status 仍为 planned（K-J1 禁改契约），本类按 YAML 原样登记以保证对拍；
            // 契约翻为 implemented 后需同步此处的 Status。
            new EventSpec("goal_created", Producer.JAVA, true, Status.PLANNED,
                    "goal:{goal_id}:created", List.of("goal_id", "status"), "public"),
            new EventSpec("goal_updated", Producer.JAVA, true, Status.PLANNED,
                    "goal:{goal_id}:updated:{version}",
                    List.of("goal_id", "status", "version"), "public"),
            new EventSpec("goal_paused", Producer.JAVA, true, Status.PLANNED,
                    "goal:{goal_id}:paused", List.of("goal_id", "status"), "public"),
            new EventSpec("goal_resumed", Producer.JAVA, true, Status.PLANNED,
                    "goal:{goal_id}:resumed", List.of("goal_id", "status"), "public"),
            new EventSpec("goal_achieved", Producer.JAVA, true, Status.PLANNED,
                    "goal:{goal_id}:achieved", List.of("goal_id", "status"), "public"),
            new EventSpec("goal_abandoned", Producer.JAVA, true, Status.PLANNED,
                    "goal:{goal_id}:abandoned", List.of("goal_id", "status"), "public"),
            new EventSpec("inbox_received", Producer.JAVA, false, Status.PLANNED,
                    "inbox:{inbox_id}:received",
                    List.of("inbox_id", "event_type", "source"), "public"),
            new EventSpec("inbox_deduplicated", Producer.JAVA, false, Status.PLANNED,
                    "inbox:{inbox_id}:deduplicated",
                    List.of("inbox_id", "event_type"), "public"),
            new EventSpec("inbox_dropped", Producer.JAVA, true, Status.PLANNED,
                    "inbox:{inbox_id}:dropped",
                    List.of("inbox_id", "event_type", "reason_code"), "public"),
            new EventSpec("inbox_decided", Producer.JAVA, true, Status.PLANNED,
                    "inbox:{inbox_id}:decided:{decision}",
                    List.of("inbox_id", "event_type", "decision"), "public"),
            new EventSpec("outbox_queued", Producer.JAVA, false, Status.PLANNED,
                    "outbox:{outbox_id}:queued",
                    List.of("outbox_id", "channel", "status"), "public"),
            new EventSpec("outbox_sent", Producer.JAVA, true, Status.PLANNED,
                    "outbox:{outbox_id}:sent",
                    List.of("outbox_id", "channel", "status"), "public"),
            new EventSpec("outbox_failed", Producer.JAVA, false, Status.PLANNED,
                    "outbox:{outbox_id}:failed:{attempts}",
                    List.of("outbox_id", "attempts", "error_code"), "public"),
            new EventSpec("outbox_dead", Producer.JAVA, true, Status.PLANNED,
                    "outbox:{outbox_id}:dead",
                    List.of("outbox_id", "attempts", "error_code"), "public"),

            // ------------------------- Python 语义事件（WB-3d 实现；已登记） -------------------------
            new EventSpec("session_opened", Producer.JAVA, false, Status.PLANNED,
                    "session:{session_id}:opened", List.of("session_id", "agent_id"), "public"),
            new EventSpec("plan_confirmed", Producer.JAVA, true, Status.PLANNED,
                    "plan:{task_id}:{plan_hash}:confirmed", List.of("plan_hash"), "public"),
            new EventSpec("run_restarted", Producer.JAVA, true, Status.PLANNED,
                    "task:{task_id}:run:{run_id}:restarted", List.of("reason_code"), "public"),
            new EventSpec("message_ws_only", Producer.PYTHON, false, Status.PLANNED,
                    "message:ws:{task_id}:{message_kind}:{content_sha256}",
                    List.of("message_kind", "content_chars", "content_sha256"), "public"),
            new EventSpec("tool_call_started", Producer.PYTHON, true, Status.PLANNED,
                    "tool_call:{task_id}:{run_id}:{step_order}:{tool_call_id}:started",
                    List.of("step_order", "tool", "tool_call_id"), "public"),
            new EventSpec("tool_call_blocked", Producer.PYTHON, true, Status.PLANNED,
                    "tool_call:{task_id}:{run_id}:{step_order}:{tool_call_id}:blocked",
                    List.of("step_order", "tool", "tool_call_id", "reason_code"), "public"),
            new EventSpec("permission_requested", Producer.PYTHON, true, Status.PLANNED,
                    "permission:{task_id}:{request_id}:requested",
                    List.of("request_id", "tool", "risk"), "public"),
            new EventSpec("permission_decided", Producer.PYTHON, true, Status.PLANNED,
                    "permission:{task_id}:{request_id}:decided",
                    List.of("request_id", "decision"), "public"),
            new EventSpec("clarify_requested", Producer.PYTHON, true, Status.PLANNED,
                    "clarify:{task_id}:{card_id}:requested",
                    List.of("card_id", "round", "message_id"), "conversation"),
            new EventSpec("clarify_resumed", Producer.PYTHON, true, Status.PLANNED,
                    "clarify:{task_id}:{card_id}:resumed:{resume_token_hash}:{decision_hash}",
                    List.of("card_id", "decision_kind", "message_id"), "conversation"),
            new EventSpec("clarify_degraded", Producer.PYTHON, true, Status.PLANNED,
                    "clarify:{task_id}:{card_id}:degraded",
                    List.of("card_id", "round", "reason_code"), "public"),
            new EventSpec("steer_submitted", Producer.PYTHON, true, Status.PLANNED,
                    "steer:{task_id}:{client_message_id}:submitted",
                    List.of("client_message_id", "queue_id", "accepted"), "public"),
            new EventSpec("steer_applied", Producer.PYTHON, true, Status.PLANNED,
                    "steer:{task_id}:{queue_id}:applied:{at_step}",
                    List.of("queue_id", "client_message_id", "at_step"), "public"),
            new EventSpec("steer_dropped", Producer.PYTHON, true, Status.PLANNED,
                    "steer:{task_id}:{queue_id}:dropped",
                    List.of("queue_id", "reason_code"), "public"),
            new EventSpec("steer_rejected", Producer.PYTHON, true, Status.PLANNED,
                    "steer:{task_id}:{client_message_id}:rejected:{reason_code}",
                    List.of("client_message_id", "reason_code"), "public"),
            new EventSpec("verification_result", Producer.PYTHON, true, Status.PLANNED,
                    "verify:{task_id}:{run_id}:{step_order}:{tool_call_id}:{mode}",
                    List.of("step_order", "tool", "tool_call_id", "mode", "status"), "public"),
            new EventSpec("completion_decided", Producer.PYTHON, true, Status.PLANNED,
                    "completion:{task_id}:{run_id}",
                    List.of("completed", "blockers_count"), "public"),
            new EventSpec("checkpoint_saved", Producer.PYTHON, true, Status.PLANNED,
                    "checkpoint:{thread_id}:{checkpoint_id}:saved",
                    List.of("thread_id", "node", "interrupted"), "public"),
            new EventSpec("checkpoint_resumed", Producer.PYTHON, true, Status.PLANNED,
                    "checkpoint:{thread_id}:{checkpoint_id}:resumed",
                    List.of("thread_id", "resume_kind"), "public"),
            new EventSpec("run_recovered", Producer.PYTHON, true, Status.PLANNED,
                    "task:{task_id}:run:{run_id}:recovered:{recovery_id}",
                    List.of("recovery_id", "divergences"), "public"),

            // ------------------------- Harness 恢复事件（H3-02；producer=java） -------------------------
            // Java 执行层在 H3-01 create/claim 成功后、调用 Python 重挂前写一条，表示「发起一次
            // waiting_input 自动恢复」。payload 只允许短字段 recovery_id/source_run_id/target_run_id/
            // policy；禁止任务正文/工具参数/命令/密钥。semantic_key 用 recovery_id（H3-01 UUID）稳定。
            new EventSpec("run_recovery_requested", Producer.JAVA, true, Status.PLANNED,
                    "task:{task_id}:recovery:{recovery_id}:requested",
                    List.of("recovery_id", "source_run_id", "target_run_id", "policy"), "public"),

            new EventSpec("error_raised", Producer.PYTHON, true, Status.PLANNED,
                    "error:{task_id}:{run_id}:{phase}:{error_class}:{message_sha256}",
                    List.of("phase", "error_code", "error_class", "message_chars", "message_sha256"),
                    "public"),

            // ------------------------- 记忆召回注入（K2-MEMORY；producer=python） -------------------------
            // 依据 contracts/events/canonical-events.yaml（K2-MEMORY）。payload 只允许召回条数/
            // 耗时/来源枚举；记忆正文只进 system prompt，不得进入事件。非关键（高频、旁路，
            // 失败不阻断任务）；开关关闭时 Python 不发本事件。
            new EventSpec("memory_recalled", Producer.PYTHON, false, Status.PLANNED,
                    "memory_recall:{task_id}:{run_id}:{query_sha256_16}",
                    List.of("private_count", "shared_count", "latency_ms", "source"), "public"),

            // ------------------------- 上下文压缩（W3.3/W8.4；producer=python） -------------------------
            // 依据 contracts/events/canonical-events.yaml（W3.3）。payload 只允许字符数/条数/
            // 策略名；消息正文、prompt 片段、工具参数与密钥**不得**进入事件。非关键（旁路可观测，
            // 压缩失败 fail-open 且不发事件）；开关关闭时 Python 不发本事件。
            new EventSpec("context_compacted", Producer.PYTHON, false, Status.PLANNED,
                    "compact:{task_id}:{run_id}:{step_order}:{before_chars}",
                    List.of("before_chars", "after_chars", "dropped_messages", "strategy"),
                    "public"),

            // ------------------------- Agent 级 token 预算（producer=python） -------------------------
            // payload 只允许 token 计数/条数与策略名；**不得**带消息正文/prompt 片段/工具参数/密钥。
            // 非关键（旁路可观测，压不到目标时 fail-open 且不发事件）。
            new EventSpec("context_budget_applied", Producer.PYTHON, false, Status.IMPLEMENTED,
                    "budget:{task_id}:{run_id}:{step_order}:{before_tokens}",
                    List.of("before_tokens", "after_tokens", "max_context_tokens",
                            "summarized_messages", "dropped_messages", "strategy"),
                    "public"),

            // ------------------------- 学习与适应（LA-1 / LA-2；producer=python） -------------------------
            // payload 只含枚举与计数，禁止记忆正文/ID 列表/内容摘要（D-LA-06）。
            new EventSpec("memory_feedback_applied", Producer.PYTHON, false, Status.IMPLEMENTED,
                    "memory_feedback:{task_id}:{run_id}:{signal}",
                    List.of("signal", "private_count", "shared_count",
                            "applied_private", "applied_shared"),
                    "public"),
            new EventSpec("reflection_completed", Producer.PYTHON, false, Status.IMPLEMENTED,
                    "reflect:{task_id}:{run_id}",
                    List.of("lessons_count", "updates_count", "skill_draft", "skipped_reason"),
                    "public"),

            // ------------------------- 技能草案（LA-3；producer=java） -------------------------
            new EventSpec("skill_draft_created", Producer.JAVA, false, Status.IMPLEMENTED,
                    "skill_draft:{draft_id}:created",
                    List.of("draft_id", "agent_id", "required_tools_count"),
                    "public"));

    private static final Map<String, EventSpec> BY_NAME;

    static {
        Map<String, EventSpec> map = new LinkedHashMap<>();
        for (EventSpec spec : CATALOG) {
            if (map.put(spec.name(), spec) != null) {
                throw new IllegalStateException("事件类型重复登记：" + spec.name());
            }
            if (spec.name().length() > EVENT_TYPE_MAX_CHARS) {
                throw new IllegalStateException(
                        "事件类型超过 " + EVENT_TYPE_MAX_CHARS + " 字符：" + spec.name());
            }
        }
        BY_NAME = Map.copyOf(map);
    }

    private EventRegistry() {
    }

    /** 全量目录（顺序与 YAML 一致，测试按名字对拍）。 */
    public static List<EventSpec> catalog() {
        return CATALOG;
    }

    /** 是否已登记（未登记类型 ingest 一律拒绝，防止实现卡私自扩展）。 */
    public static boolean isKnown(String eventType) {
        return eventType != null && BY_NAME.containsKey(eventType);
    }

    /** 按名字取定义；未登记返回 {@code null}。 */
    public static EventSpec spec(String eventType) {
        return eventType == null ? null : BY_NAME.get(eventType);
    }

    /** 关键事件判定：未登记类型一律按关键处理（fail-closed，宁可拒绝不放行）。 */
    public static boolean isCritical(String eventType) {
        EventSpec spec = spec(eventType);
        return spec == null || spec.critical();
    }
}
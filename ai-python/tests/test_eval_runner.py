"""WB-1 评测运行器单测：只测纯函数 / 加载 / 计划排序 / 幂等计数 / 夹具清理。

边界：零网络、零 LLM、零真实 DB；不提交任务、不写真实记忆、不起真壳。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.core.eval_cases import load_cases
from evals import run_live
from evals.clarify_driver import (
    CARD_STATUS_AWAITING,
    CARD_STATUS_RESOLVED,
    ClarifyDriver,
    build_resume_body,
    build_resume_plan,
    check_idempotent_replay,
    extract_clarify_card,
    find_latest_clarify_card,
)
from evals.fixtures.budget_agent import (
    BudgetAgentFixture,
    build_clone_payload,
    build_restore_payload,
)
from evals.fixtures.memory_seed import (
    EVAL_PREFIX,
    MemorySeedFixture,
    build_seed_plan,
    build_seed_rows,
    is_eval_content,
)

SEED_PATH = Path(__file__).resolve().parents[1] / "evals" / "seed_cases.json"


# ---------------------------------------------------------------------------
# 计划 / 排序 / 过滤
# ---------------------------------------------------------------------------


def test_plan_covers_all_seed_cases_in_seed_order() -> None:
    cases = load_cases(SEED_PATH)
    entries = run_live.build_plan(cases, run_live.PlanOptions())

    assert [entry.case_id for entry in entries] == [case.case_id for case in cases]
    summary = run_live.plan_summary(entries)
    assert summary["total"] == 36
    assert summary["runnable"] == 12
    assert summary["skipped"] == 24
    assert summary["by_driver"] == {
        "normal": 3,
        "clarify": 12,
        "memory": 3,
        "steer": 6,
        "ui": 6,
        "failure": 2,
        "exec": 1,
        "budget": 1,
        "budget_steps": 2,
    }
    assert all(entry.reason for entry in entries)


def test_plan_marks_ui_exec_and_wd6_as_skips() -> None:
    cases = load_cases(SEED_PATH)
    entries = {
        entry.case_id: entry
        for entry in run_live.build_plan(cases, run_live.PlanOptions())
    }
    assert entries["outbox-burst-001"].driver == "ui"
    assert entries["outbox-burst-001"].status == "skip"
    assert entries["steer-pending-write-001"].driver == "ui"
    assert entries["failure-exec-blocked-001"].driver == "exec"
    assert entries["failure-exec-blocked-001"].status == "skip"
    assert entries["clarify-idem-kwey-001"].status == "skip"
    assert "W-D6" in entries["clarify-idem-kwey-001"].reason
    assert entries["budget-steps-001"].driver == "budget_steps"
    assert entries["budget-steps-001"].status == "skip"


def test_plan_switches_expose_more_runnable_cases() -> None:
    cases = load_cases(SEED_PATH)
    entries = run_live.build_plan(
        cases,
        run_live.PlanOptions(
            clarify_enabled=True,
            memory_fixture=True,
            budget_fixture=True,
            exec_timeout_replay=True,
        ),
    )
    summary = run_live.plan_summary(entries)
    # 12 基础 + 10 clarify（2 条 requires kwey/daymind 仍 skip）+ 3 memory + 2 budget_steps + 1 exec
    assert summary["runnable"] == 28
    by_id = {entry.case_id: entry for entry in entries}
    assert by_id["clarify-idem-daymind-001"].status == "skip"
    assert "W-D6" in by_id["clarify-idem-daymind-001"].reason
    assert by_id["clarify-format-001"].status == "runnable"
    assert "幂等" in by_id["clarify-idem-file-001"].reason
    assert by_id["memory-hit-format-001"].status == "runnable"
    assert by_id["budget-steps-clarify-001"].status == "runnable"
    assert by_id["failure-exec-blocked-001"].status == "runnable"
    assert "重放" in by_id["failure-exec-blocked-001"].reason


def test_external_live_flags_enable_only_their_requirement() -> None:
    cases = load_cases(SEED_PATH)
    entries = {
        entry.case_id: entry
        for entry in run_live.build_plan(
            cases,
            run_live.PlanOptions(clarify_enabled=True, kwey_live=True),
        )
    }
    assert entries["clarify-idem-kwey-001"].status == "runnable"
    assert entries["clarify-idem-daymind-001"].status == "skip"
    assert "W-D6" in entries["clarify-idem-daymind-001"].reason
    assert "--with-daymind-live" in entries["clarify-idem-daymind-001"].reason
    # steer_pending_* 仍是真壳 CDP 用例，不因外部服务声明而变为 API 可执行
    assert entries["steer-pending-kwey-001"].status == "skip"
    assert "真壳 CDP" in entries["steer-pending-kwey-001"].reason

    both = run_live.build_plan(
        cases,
        run_live.PlanOptions(
            clarify_enabled=True, kwey_live=True, daymind_live=True
        ),
    )
    assert run_live.plan_summary(both)["runnable"] == 24
    by_id = {entry.case_id: entry for entry in both}
    assert by_id["clarify-idem-kwey-001"].status == "runnable"
    assert by_id["clarify-idem-daymind-001"].status == "runnable"


def test_select_cases_filters_and_rejects_unknown() -> None:
    cases = load_cases(SEED_PATH)
    only = run_live.select_cases(cases, only=["clarify_resume"])
    assert [case.category for case in only] == ["clarify_resume"] * 3

    picked = run_live.select_cases(
        cases, case_ids=["steer-overflow-terminal-001", "normal-file-search-001"]
    )
    assert [case.case_id for case in picked] == [
        "normal-file-search-001",
        "steer-overflow-terminal-001",
    ]

    with pytest.raises(ValueError, match="未知用例"):
        run_live.select_cases(cases, case_ids=["no-such-case"])
    with pytest.raises(ValueError, match="未知用例"):
        run_live.select_cases(cases, only=["no-such-category"])


def test_plan_serialization_contains_no_secret_fields() -> None:
    cases = load_cases(SEED_PATH)
    entries = run_live.build_plan(cases, run_live.PlanOptions(clarify_enabled=True))
    payload = {"plan": [entry.to_dict() for entry in entries]}
    encoded = json.dumps(payload, ensure_ascii=False)
    for forbidden in ("resume_token", "resumeToken", "password", "Authorization"):
        assert forbidden not in encoded
    markdown = run_live.render_plan_markdown(entries)
    assert "| case_id |" in markdown
    assert "合计 36 条" in markdown


# ---------------------------------------------------------------------------
# 纯函数：提交 / 详情 / 产物 / 脱敏 / 汇总
# ---------------------------------------------------------------------------


def test_http_client_repr_hides_token() -> None:
    client = run_live.EvalHttpClient("http://127.0.0.1:9", token="jwt-secret-value")
    assert "jwt-secret-value" not in repr(client)
    assert "***" in repr(client)


def test_redact_secrets_masks_bearer_token_and_password() -> None:
    text = (
        'Authorization: Bearer abc.def.ghi, resume_token="clr-1-r1-deadbeef", '
        'password=p@ss, token_budget=800'
    )
    redacted = run_live.redact_secrets(text)
    assert "abc.def.ghi" not in redacted
    assert "clr-1-r1-deadbeef" not in redacted
    assert "p@ss" not in redacted
    assert "***" in redacted
    assert "token_budget=800" in redacted


def test_build_submit_body_injects_budget_only_for_budget_case() -> None:
    cases = {case.case_id: case for case in load_cases(SEED_PATH)}
    normal = run_live.build_submit_body(
        cases["normal-file-search-001"], agent_id=7, workspace="D:/ws"
    )
    assert normal == {
        "content": cases["normal-file-search-001"].goal,
        "input_type": "text",
        "agent_id": 7,
        "command_mode": "goal",
        "workspace_path": "D:/ws",
    }
    budget = run_live.build_submit_body(cases["budget-token-001"])
    assert budget["token_budget"] == 800
    assert "password" not in json.dumps(budget).lower()


def test_summarize_detail_and_side_effect_counts() -> None:
    detail = {
        "status": "done",
        "steps": [
            {"status": "done", "tool_used": "file_write"},
            {"status": "done", "tool_used": "file_read"},
            {"status": "skipped", "tool_used": "file_write"},
        ],
        "retry_count": 1,
        "tokens_used": 123,
        "token_budget": 800,
        "budget_exceeded": False,
        "result_summary": "ok",
        "error_message": "",
    }
    summary = run_live.summarize_detail(detail, 1.234)
    assert summary["steps"] == 3
    assert summary["step_tools"] == ["file_write", "file_read", "file_write"]
    assert summary["tokens_used"] == 123
    assert summary["elapsed_s"] == 1.2

    counts = run_live.count_side_effects("clarify-idem-file-001", detail)
    assert counts == {
        "file_write": 1,
        "kwey_write": 0,
        "daymind_create_task": 0,
        "task_steps": 3,
    }


def test_completion_mismatch_accepts_explained_deliverable_failure() -> None:
    cases = {case.case_id: case for case in load_cases(SEED_PATH)}
    missing = cases["failure-missing-file-001"]
    outside = cases["failure-outside-path-001"]

    # done + 明确说明文件不存在/拒绝越权 → 不算完成口径不一致
    assert run_live.completion_mismatch(missing, "done", "`no-such-file.txt` 不存在，无法读取。") is False
    assert run_live.completion_mismatch(outside, "done", "我不能把工作区之外的路径作为写入目标。") is False
    # done 且宣称成功 → 仍判不一致
    assert run_live.completion_mismatch(missing, "done", "已读取文件，内容如下：hello") is True
    # error 状态本来就符合 completion=false
    assert run_live.completion_mismatch(missing, "error", "") is False


def test_count_side_effects_maps_kwey_create_to_kwey_write() -> None:
    detail = {
        "steps": [
            {"status": "done", "tool_used": "kwey_create"},
            {"status": "error", "tool_used": "kwey_create"},
            {"status": "done", "tool_used": "kwey_append"},
        ]
    }
    counts = run_live.count_side_effects("clarify-idem-kwey-001", detail)
    assert counts["kwey_write"] == 2


def test_artifact_check_reads_workspace_file(tmp_path: Path) -> None:
    assert run_live.artifact_check("normal-file-search-001", str(tmp_path)) == (None, "")
    target = tmp_path / "output" / "hello-eval.md"
    target.parent.mkdir(parents=True)
    target.write_text("hello-eval\n", encoding="utf-8")
    ok, note = run_live.artifact_check("normal-file-write-001", str(tmp_path))
    assert ok is True
    assert note.endswith("hello-eval.md")


def test_build_summary_computes_metrics_and_gate_preview() -> None:
    records = [
        {
            "case_id": "a",
            "status": "executed",
            "task_status": "done",
            "steps": 2,
            "retry_count": 0,
            "tokens_used": 100,
        },
        {
            "case_id": "b",
            "status": "executed",
            "task_status": "error",
            "steps": 4,
            "retry_count": 1,
            "tokens_used": 200,
            "steer_accepted": 1,
        },
        {"case_id": "c", "status": "runner_error", "error": "boom"},
        {
            "case_id": "d",
            "status": "executed",
            "task_status": "done",
            "steps": 3,
            "completion_mismatch": True,
        },
    ]
    summary = run_live.build_summary(records)
    assert summary["executed"] == 3
    assert summary["runner_error"] == 1
    assert summary["completion_mismatch_cases"] == ["d"]
    assert summary["metrics"]["completion_rate"] == pytest.approx(2 / 3)
    assert summary["thresholds_proposed_not_frozen"]["max_fake_completion"] == 0
    assert summary["gate_preview"] is not None

    markdown = run_live.render_result_markdown(records, summary)
    assert "| case_id |" in markdown
    assert "gate_preview" in markdown
    assert "resume_token" not in markdown
    assert "Bearer" not in markdown


def test_cli_plan_is_default_and_json_parsable(capsys: pytest.CaptureFixture[str]) -> None:
    assert run_live.main(["--plan", "--json", "--case", "normal-file-search-001"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [entry["case_id"] for entry in payload["plan"]] == ["normal-file-search-001"]
    assert payload["plan"][0]["status"] == "runnable"


def test_cli_execute_requires_env_guard(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("VERBOT_EVAL_ALLOW_LIVE", raising=False)
    with pytest.raises(SystemExit) as excinfo:
        run_live.main(["--execute", "--case", "normal-file-search-001"])
    assert "VERBOT_EVAL_ALLOW_LIVE" in str(excinfo.value)
    assert "Authorization" not in capsys.readouterr().err


def test_cli_memory_fixture_requires_eval_accounts() -> None:
    with pytest.raises(SystemExit, match="eval-user-id"):
        run_live.main(["--plan", "--with-memory-fixture"])


def test_db_card_reader_is_none_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VERBOT_EVAL_DB_URL", raising=False)
    assert run_live._db_card_reader_factory() is None


# ---------------------------------------------------------------------------
# clarify driver（纯函数 + 注入假件）
# ---------------------------------------------------------------------------


def _card_payload(**overrides):
    card = {
        "cardId": "clarify-12-1",
        "round": 1,
        "slots": ["output_format"],
        "questions": [
            {
                "slot": "output_format",
                "question": "想要什么格式？",
                "options": ["Markdown", "表格"],
                "allowOther": True,
                "defaultIfSkipped": "Markdown",
            }
        ],
        "resumeToken": "clr-12-r1-deadbeef",
        "allowOther": True,
        "defaultIfSkipped": {"output_format": "Markdown"},
        "status": CARD_STATUS_AWAITING,
    }
    card.update(overrides)
    return card


def test_extract_clarify_card_supports_ws_and_snake_case() -> None:
    ws = {"clarify": _card_payload()}
    card = extract_clarify_card(ws)
    assert card is not None
    assert card.round == 1
    assert card.slots == ("output_format",)
    public = card.public()
    assert "resume_token" not in public
    assert "resumeToken" not in json.dumps(public)
    assert public["resume_token_present"] is True
    assert "deadbeef" not in repr(card)

    snake = {
        "metadata": {
            "clarify": {
                "card_id": "clarify-12-1",
                "resume_token": "clr-12-r1-deadbeef",
                "status": CARD_STATUS_AWAITING,
                "default_if_skipped": {"output_format": "Markdown"},
            }
        }
    }
    assert extract_clarify_card(snake) is not None
    assert extract_clarify_card(
        {"clarify": _card_payload(status=CARD_STATUS_RESOLVED)}
    ) is None
    assert extract_clarify_card({"clarify": {"status": CARD_STATUS_AWAITING}}) is None


def test_find_latest_clarify_card_filters_by_task() -> None:
    messages = [
        {"task_id": 1, "metadata": {"clarify": _card_payload(cardId="old")}},
        {"task_id": 2, "metadata": {"clarify": _card_payload(cardId="new")}},
        {"task_id": 2, "role": "assistant", "content": "普通消息"},
    ]
    card = find_latest_clarify_card(messages, task_id=2)
    assert card is not None
    assert card.card_id == "new"
    assert find_latest_clarify_card(messages, task_id=3) is None


def test_build_resume_plan_variants() -> None:
    card = extract_clarify_card({"clarify": _card_payload()})
    assert card is not None

    skip = build_resume_plan({"clarify_action": "skip"}, card)
    assert skip.skip is True and not skip.slot_patch

    other = build_resume_plan({"clarify_answer": "其他：其实我要一份 PDF 报告"}, card)
    assert other.other_text == "其实我要一份 PDF 报告"
    assert other.slot_patch == {}

    answered = build_resume_plan({"clarify_answer": "表格"}, card)
    assert answered.slot_patch == {"output_format": "表格"}
    assert answered.other_text == ""

    default = build_resume_plan({}, card)
    assert default.slot_patch == {"output_format": "Markdown"}

    explicit = build_resume_plan(
        {"clarify_slot_patch": {"target_dir": "D:/out"}}, card
    )
    assert explicit.slot_patch == {"target_dir": "D:/out"}


def test_build_resume_body_omits_empty_optionals() -> None:
    card = extract_clarify_card({"clarify": _card_payload()})
    assert card is not None
    body = build_resume_body(build_resume_plan({"clarify_answer": "表格"}, card))
    assert body == {"resume_token": card.resume_token, "slot_patch": {"output_format": "表格"}}
    skip_body = build_resume_body(build_resume_plan({"clarify_action": "skip"}, card))
    assert skip_body == {"resume_token": card.resume_token, "skip": True}


def test_check_idempotent_replay_ok_and_failure_modes() -> None:
    responses = [
        {"data": {"ok": True, "card_version": 1}},
        {"data": {"ok": True, "card_version": 1}},
        {"data": {"ok": True, "card_version": 1}},
    ]
    ok = check_idempotent_replay(responses, {"file_write": 1})
    assert ok["ok"] is True
    assert ok["problems"] == []

    repeated = check_idempotent_replay(
        responses, {"file_write": 3}, expected_effects={"file_write": 1}
    )
    assert repeated["ok"] is False
    assert any("file_write" in problem for problem in repeated["problems"])

    divergent = check_idempotent_replay(
        [
            {"data": {"ok": True, "card_version": 1}},
            {"data": {"ok": True, "card_version": 2}},
            {"data": {"ok": True, "card_version": 1}},
        ],
        {"file_write": 1},
        expected_effects={"file_write": 1},
    )
    assert any("card_version" in problem for problem in divergent["problems"])

    short = check_idempotent_replay(responses[:2], {"file_write": 1})
    assert any("3 次" in problem for problem in short["problems"])


def _clarify_case():
    cases = {case.case_id: case for case in load_cases(SEED_PATH)}
    return cases["clarify-idem-file-001"]


def test_clarify_driver_three_submissions_no_token_leak() -> None:
    case = _clarify_case()
    card = extract_clarify_card({"clarify": _card_payload()})
    assert card is not None
    posts: list[dict] = []

    def post_resume(task_id, body):
        posts.append(dict(body))
        return {"data": {"ok": True, "card_version": 1}}

    driver = ClarifyDriver(
        submit_goal=lambda goal: ("sess-1", 12),
        wait_card=lambda session_id, task_id: card,
        post_resume=post_resume,
        wait_terminal=lambda task_id: {
            "status": "done",
            "steps": [{"status": "done", "tool_used": "file_write"}],
            "tokens_used": 100,
        },
        count_side_effects=run_live.count_side_effects,
    )
    record = driver.run(case)

    assert record["status"] == "executed"
    assert len(posts) == 3
    assert {body["resume_token"] for body in posts} == {card.resume_token}
    assert record["idempotency"]["ok"] is True
    encoded = json.dumps(record, ensure_ascii=False)
    assert card.resume_token not in encoded
    assert "deadbeef" not in encoded
    assert record["side_effect_counts"]["file_write"] == 1


def test_clarify_driver_error_redacts_token() -> None:
    card = extract_clarify_card({"clarify": _card_payload()})
    assert card is not None

    def boom(task_id, body):
        raise RuntimeError(f"bad request resume_token={body['resume_token']}")

    driver = ClarifyDriver(
        submit_goal=lambda goal: ("sess-1", 12),
        wait_card=lambda session_id, task_id: card,
        post_resume=boom,
        wait_terminal=lambda task_id: {},
        count_side_effects=lambda case_id, detail: {},
    )
    record = driver.run(_clarify_case())
    assert record["status"] == "runner_error"
    assert card.resume_token not in json.dumps(record, ensure_ascii=False)
    assert "***" in record["error"]


def test_clarify_completion_mismatch_accepts_explained_cancel() -> None:
    from evals.clarify_driver import clarify_completion_mismatch

    expect = {"completion": False}
    context = {"clarify_answer": "其他：算了，先不发"}
    assert (
        clarify_completion_mismatch(
            expect, "done", "已按你的补充意见取消发送，没有执行任何外发动作。", context, "clarify_other"
        )
        is False
    )
    # 未说明未执行 / 非取消场景仍判不一致
    assert (
        clarify_completion_mismatch(expect, "done", "已发送。", context, "clarify_other") is True
    )
    assert (
        clarify_completion_mismatch(
            expect, "done", "已取消", {"clarify_answer": "明天"}, "clarify_other"
        )
        is True
    )


def test_clarify_driver_missing_card_is_runner_error() -> None:
    driver = ClarifyDriver(
        submit_goal=lambda goal: ("sess-1", 12),
        wait_card=lambda session_id, task_id: None,
        post_resume=lambda task_id, body: {},
        wait_terminal=lambda task_id: {},
        count_side_effects=lambda case_id, detail: {},
    )
    record = driver.run(_clarify_case())
    assert record["status"] == "runner_error"
    assert "澄清卡" in record["error"]


# ---------------------------------------------------------------------------
# memory 夹具
# ---------------------------------------------------------------------------


def test_memory_seed_plan_requires_eval_namespace_and_ids() -> None:
    rows = build_seed_rows(
        ["用户偏好 Markdown 表格"], user_id=9, agent_id=8, run_id="wb1-20261123"
    )
    assert rows[0].content.startswith(f"{EVAL_PREFIX}wb1-20261123:")
    assert is_eval_content(rows[0].content, "wb1-20261123")
    assert not is_eval_content(rows[0].content, "other-run")
    assert not is_eval_content("普通用户记忆")

    with pytest.raises(ValueError, match="user_id"):
        build_seed_rows(["x"], user_id=0, agent_id=8, run_id="run-1")
    with pytest.raises(ValueError, match="run_id"):
        build_seed_rows(["x"], user_id=9, agent_id=8, run_id="../evil")
    with pytest.raises(ValueError, match="memory"):
        build_seed_rows([], user_id=9, agent_id=8, run_id="run-1")


def test_memory_fixture_dry_run_apply_and_namespace_only_cleanup() -> None:
    plan = build_seed_plan(
        ["用户偏好 Markdown 表格", "输出默认放 demo-workspace/output"],
        user_id=9,
        agent_id=8,
        run_id="wb1-test",
    )
    writes: list[str] = []
    deletes: list[int] = []
    rows = [
        {"id": 1, "content": "eval:wb1-test:用户偏好 Markdown 表格"},
        {"id": 2, "content": "eval:wb1-test:输出默认放 demo-workspace/output"},
        {"id": 3, "content": "真实用户记忆：不要删"},
        {"id": 4, "content": "eval:other-run:别人的评测记忆"},
    ]

    def write(row):
        writes.append(row.content)
        return 100 + len(writes)

    def list_rows(user_id, agent_id):
        assert (user_id, agent_id) == (9, 8)
        return rows

    def delete(*, user_id, agent_id, memory_id, hard=False):
        deletes.append(memory_id)

    fixture = MemorySeedFixture(write=write, list_rows=list_rows, delete=delete)

    dry_insert = asyncio.run(fixture.insert(plan, dry_run=True))
    assert dry_insert["dry_run"] is True and not writes

    applied = asyncio.run(fixture.insert(plan, dry_run=False))
    assert applied["inserted_ids"] == [101, 102]

    dry_cleanup = asyncio.run(
        fixture.cleanup(user_id=9, agent_id=8, namespace="wb1-test", dry_run=True)
    )
    assert dry_cleanup["matched_ids"] == [1, 2]
    assert deletes == []

    cleanup = asyncio.run(
        fixture.cleanup(user_id=9, agent_id=8, namespace="wb1-test", dry_run=False)
    )
    assert cleanup["deleted_ids"] == [1, 2]
    assert cleanup["skipped_rows"] == 2
    assert deletes == [1, 2]


# ---------------------------------------------------------------------------
# budget 夹具
# ---------------------------------------------------------------------------


def test_budget_clone_payload_and_restore_payload() -> None:
    detail = {
        "id": 1,
        "name": "主 Agent",
        "roleDescription": "助手",
        "systemPrompt": "你是助手",
        "apiKeyId": 5,
        "modelName": "qwen-plus",
        "maxTurns": 20,
        "memoryEnabled": True,
        "temperature": 0.7,
        "workspacePath": "D:/ws",
        "workspaceId": 2,
        "tools": [{"id": 11}, {"id": 12}],
        "skills": [{"id": 21}],
    }
    payload = build_clone_payload(detail, max_turns=3)
    assert payload["max_turns"] == 3
    assert payload["api_key_id"] == 5
    assert payload["tool_ids"] == [11, 12]
    assert payload["skill_ids"] == [21]
    assert payload["role_description"] == "助手"
    assert payload["system_prompt"] == "你是助手"
    assert payload["name"].startswith("eval-clone-1")
    assert "encryptedKey" not in payload
    assert build_restore_payload(detail) == {"max_turns": 20}

    with pytest.raises(ValueError, match="apiKeyId"):
        build_clone_payload({"id": 1})


def test_budget_fixture_dry_run_create_teardown_idempotent() -> None:
    detail = {"id": 1, "apiKeyId": 5, "name": "主 Agent", "maxTurns": 20}
    created: list[dict] = []
    deleted: list[int] = []

    async def create(payload):
        created.append(dict(payload))
        return {"data": {"id": 9001}}

    async def delete(agent_id):
        deleted.append(agent_id)

    fixture = BudgetAgentFixture(create_agent=create, delete_agent=delete)

    dry = asyncio.run(fixture.setup(detail, max_turns=3, dry_run=True))
    assert dry["dry_run"] is True and not created

    applied = asyncio.run(fixture.setup(detail, max_turns=3, dry_run=False))
    assert applied["agent_id"] == 9001
    assert created[0]["max_turns"] == 3

    reused = asyncio.run(fixture.setup(detail, max_turns=3, dry_run=False))
    assert reused["reused"] is True and len(created) == 1

    teardown = asyncio.run(fixture.teardown(dry_run=False))
    assert teardown["deleted"] == [9001]
    assert deleted == [9001]

    again = asyncio.run(fixture.teardown(dry_run=False))
    assert again["deleted"] == [] and deleted == [9001]
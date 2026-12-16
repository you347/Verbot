#!/usr/bin/env python3
"""上下文压缩 token 水位离线校准（真实 Qwen tokenizer + 确定性压缩策略）。

能力
----
- 用仓库内固定 Qwen tokenizer 词表（``ai-python/app/context/assets/qwen.tiktoken``）
  构造三类长任务历史：中文对话/工具结果、英文代码/工具结果、混合；
- 测量旧 ``chars/4`` 估算相对真实 token 的偏差；
- 扫描 ``context_compression_trigger_tokens / target_tokens`` 候选水位，验证：
  触发/不触发、压缩后 token 与目标达成、前缀与最近窗口保持、工具配对与账本坐标保留、幂等性；
- 输出 JSON + Markdown 可复现报告（默认 ``ai-python/evals/out/``），不联网、不调 LLM。

运行::

    python scripts/calibrate_context_watermarks.py
    python scripts/calibrate_context_watermarks.py --out-dir ai-python/evals/out
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
AI_PYTHON = ROOT / "ai-python"
if str(AI_PYTHON) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON))

from app.context.compression import (  # noqa: E402
    COMPRESSED_MARKER,
    DEFAULT_KEEP_RECENT,
    DEFAULT_TARGET_TOKENS,
    DEFAULT_TRIGGER_TOKENS,
    CompressionConfig,
    compress_messages,
    message_role,
)
from app.context.tokenizer import (  # noqa: E402
    count_messages_tokens,
    tokenizer_backend,
)

DEFAULT_SCALES = (16_000, 24_000, 30_000, 40_000, 48_000)
GRID_TRIGGERS = (16_000, 24_000, 30_000, 40_000, 48_000)
GRID_TARGET_RATIOS = (0.4, 0.5, 0.6)
LEDGER_REF = "tool_result_events#12345"

_ZH_BODY = (
    "历史工具结果：本次检索返回了项目结构、依赖配置与若干业务模块说明，"
    "其中需要重点核对工作区路径限制、任务状态流转与幂等约束。"
    "以上内容仅用于历史上下文，请勿在摘要中复述原文细节。"
)
_EN_BODY = (
    "tool output: repository scan found src/service.py, tests/test_service.py, "
    "and pyproject.toml; key symbols include handle_request, parse_config, "
    "and retry_policy; previous verification passed with sha256=0123abcd.\n"
    "def handle_request(payload: dict) -> dict:\n"
    "    return {'ok': True, 'items': payload.get('items', [])}\n"
)


def _turn_text(profile: str, index: int, kind: str) -> str:
    if profile == "zh_chat":
        body = _ZH_BODY
    elif profile == "en_code":
        body = _EN_BODY
    else:
        body = _ZH_BODY if index % 2 == 0 else _EN_BODY
    repeats = 12 if kind == "assistant" else 18
    prefix = f"[{profile} turn={index} kind={kind}] "
    suffix = f"\n{LEDGER_REF}" if kind == "tool" else ""
    return prefix + "\n".join(body for _ in range(repeats)) + suffix


def build_workload(profile: str, target_tokens: int) -> dict[str, Any]:
    """确定性构造与 orchestrator 同构的长上下文（system + 多轮 tool 循环 + 当前任务）。"""
    system = {
        "type": "system",
        "content": "【系统指令】\n"
        + "【记忆召回】用户偏好：回答简洁、保留路径与验证证据。\n" * 30,
    }
    current = {
        "type": "human",
        "content": "当前任务：基于以上历史继续完成任务，保持约束与交付物一致。",
    }
    messages: list[dict[str, Any]] = [system]
    tokens = count_messages_tokens([system])
    index = 0
    while True:
        call_id = f"call_{index}"
        assistant = {
            "type": "ai",
            "content": _turn_text(profile, index, "assistant"),
            "tool_calls": [
                {
                    "name": "file_read",
                    "args": {"path": f"/workspace/src/mod_{index}.py"},
                    "id": call_id,
                }
            ],
        }
        tool = {
            "type": "tool",
            "name": "file_read",
            "tool_call_id": call_id,
            "content": _turn_text(profile, index, "tool"),
        }
        user = {
            "type": "human",
            "content": f"第 {index} 轮补充约束：只保留与目标相关的证据。",
        }
        turn = [user, assistant, tool]
        turn_tokens = count_messages_tokens(turn)
        if tokens + turn_tokens >= target_tokens and index > 0:
            break
        messages.extend(turn)
        tokens += turn_tokens
        index += 1
    messages.append(current)
    return {
        "profile": profile,
        "target_tokens": target_tokens,
        "turn_count": index,
        "messages": messages,
        "tokens": count_messages_tokens(messages),
        "chars": sum(len(str(m.get("content") or "")) for m in messages),
    }


def _tool_pairs(messages: list[dict[str, Any]]) -> set[str]:
    ids: set[str] = set()
    for m in messages:
        for call in m.get("tool_calls") or []:
            if isinstance(call, dict) and call.get("id"):
                ids.add(str(call["id"]))
        if m.get("tool_call_id"):
            ids.add(str(m["tool_call_id"]))
    return ids


def evaluate_config(
    workload: dict[str, Any], *, trigger_tokens: int, target_tokens: int, keep_recent: int
) -> dict[str, Any]:
    original = workload["messages"]
    before = copy.deepcopy(original)
    config = CompressionConfig(
        enabled=True,
        trigger_tokens=trigger_tokens,
        target_tokens=target_tokens,
        keep_recent=keep_recent,
    ).clamped()
    result = compress_messages(before, config)
    after_tokens = count_messages_tokens(before)
    stats = result.stats
    # 最近窗口边界（与压缩模块同一函数，校验窗口原样保留）
    from app.context.compression import _recent_boundary  # noqa: PLC0415

    boundary = _recent_boundary(original, config.keep_recent)
    role_ok = all(
        message_role(original[i]) == message_role(before[i])
        for i in range(len(original))
    )
    protected_messages_ok = all(
        original[i] == before[i]
        for i in range(len(original))
        if message_role(original[i]) in ("system", "user")
    )
    protected_prefix_ok = role_ok and protected_messages_ok
    recent_unchanged = original[boundary:] == before[boundary:]
    tool_pairs_ok = _tool_pairs(original) == _tool_pairs(before)
    refs_before = sum(str(m.get("content") or "").count(LEDGER_REF) for m in original)
    refs_after = sum(str(m.get("content") or "").count(LEDGER_REF) for m in before)
    second = compress_messages(copy.deepcopy(before), config)
    return {
        "trigger_tokens": config.trigger_tokens,
        "target_tokens": config.target_tokens,
        "keep_recent": config.keep_recent,
        "before_tokens": workload["tokens"],
        "before_chars": workload["chars"],
        "applied": bool(stats is not None),
        "after_tokens": after_tokens,
        "after_chars": (
            stats.after_chars if stats is not None else workload["chars"]
        ),
        "dropped_messages": stats.dropped_messages if stats is not None else 0,
        "compression_ratio": round(after_tokens / workload["tokens"], 4),
        "target_met": (not result.applied) or after_tokens <= config.target_tokens,
        "protected_prefix_unchanged": protected_prefix_ok,
        "recent_window_unchanged": recent_unchanged,
        "tool_pairs_preserved": tool_pairs_ok,
        "ledger_refs_before": refs_before,
        "ledger_refs_after": refs_after,
        "ledger_refs_preserved": refs_before == refs_after,
        "idempotent_on_second_pass": second.stats is None,
        "compressed_marker_present": any(
            str(m.get("content") or "").startswith(COMPRESSED_MARKER) for m in before
        ),
    }


def calibrate(profiles: tuple[str, ...], scales: tuple[int, ...], keep_recent: int) -> dict[str, Any]:
    workloads: dict[str, dict[str, Any]] = {}
    default_runs: list[dict[str, Any]] = []
    tokenizer_rows: list[dict[str, Any]] = []
    for profile in profiles:
        for scale in scales:
            wl = build_workload(profile, scale)
            key = f"{profile}@{scale}"
            workloads[key] = wl
            chars_per_token = wl["chars"] / wl["tokens"] if wl["tokens"] else 0.0
            est = wl["chars"] / 4
            err = (est - wl["tokens"]) / wl["tokens"] * 100 if wl["tokens"] else 0.0
            tokenizer_rows.append(
                {
                    "profile": profile,
                    "scale": scale,
                    "turn_count": wl["turn_count"],
                    "actual_tokens": wl["tokens"],
                    "chars": wl["chars"],
                    "chars_per_token": round(chars_per_token, 3),
                    "chars_div4_estimate": round(est, 1),
                    "estimate_error_pct": round(err, 1),
                }
            )
            run = evaluate_config(
                wl,
                trigger_tokens=DEFAULT_TRIGGER_TOKENS,
                target_tokens=DEFAULT_TARGET_TOKENS,
                keep_recent=keep_recent,
            )
            run.update({"profile": profile, "scale": scale, "key": key})
            default_runs.append(run)

    # 在最大水位负载上扫描候选 (trigger, target ratio)
    sweep: list[dict[str, Any]] = []
    largest = max(scales)
    for profile in profiles:
        wl = workloads[f"{profile}@{largest}"]
        for trigger in GRID_TRIGGERS:
            for ratio in GRID_TARGET_RATIOS:
                target = int(trigger * ratio)
                row = evaluate_config(
                    wl,
                    trigger_tokens=trigger,
                    target_tokens=target,
                    keep_recent=keep_recent,
                )
                row.update(
                    {"profile": profile, "scale": largest, "target_ratio": ratio}
                )
                sweep.append(row)

    # 推荐：所有 profile 在 48k 负载上目标可达、保护项全通过；优先保留默认水位，
    # 否则选择能覆盖全部 profile 的最高 trigger（最小侵入）。
    def _ok(row: dict[str, Any]) -> bool:
        return bool(
            row["applied"]
            and row["target_met"]
            and row["protected_prefix_unchanged"]
            and row["recent_window_unchanged"]
            and row["tool_pairs_preserved"]
            and row["ledger_refs_preserved"]
            and row["idempotent_on_second_pass"]
        )

    candidates: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for row in sweep:
        candidates.setdefault((row["trigger_tokens"], row["target_tokens"]), []).append(row)
    passing = [
        key for key, rows in candidates.items() if all(_ok(row) for row in rows)
    ]
    default_key = (DEFAULT_TRIGGER_TOKENS, DEFAULT_TARGET_TOKENS)
    if default_key in passing:
        recommended_key = default_key
        recommendation_note = "默认 30000/15000 在所有 profile 的 48k 负载上目标可达且保护项通过，建议保持默认。"
    elif passing:
        recommended_key = max(passing, key=lambda k: (k[0], k[1]))
        recommendation_note = (
            f"默认水位未覆盖全部 profile；建议采用 trigger={recommended_key[0]} / target={recommended_key[1]}。"
        )
    else:
        recommended_key = default_key
        recommendation_note = "候选网格均未同时满足保护项与目标可达，建议保持默认并人工复核。"

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "tokenizer_backend": tokenizer_backend(),
        "defaults": {
            "trigger_tokens": DEFAULT_TRIGGER_TOKENS,
            "target_tokens": DEFAULT_TARGET_TOKENS,
            "keep_recent": keep_recent,
        },
        "profiles": list(profiles),
        "scales": list(scales),
        "tokenizer_calibration": tokenizer_rows,
        "default_runs": default_runs,
        "sweep_largest_scale": sweep,
        "recommendation": {
            "trigger_tokens": recommended_key[0],
            "target_tokens": recommended_key[1],
            "note": recommendation_note,
            "passing_candidates": [
                {"trigger_tokens": k[0], "target_tokens": k[1]} for k in sorted(passing)
            ],
        },
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# 上下文压缩 Token 水位校准报告（离线）",
        "",
        f"- generated_at: {report['generated_at']}",
        f"- tokenizer_backend: {report['tokenizer_backend']}",
        f"- defaults: trigger={report['defaults']['trigger_tokens']} / "
        f"target={report['defaults']['target_tokens']} / keep_recent={report['defaults']['keep_recent']}",
        "",
        "## 1. Qwen tokenizer 与 chars/4 估算偏差",
        "",
        "| profile | scale | turns | actual_tokens | chars | chars/token | chars/4 estimate | error% |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in report["tokenizer_calibration"]:
        lines.append(
            f"| {row['profile']} | {row['scale']} | {row['turn_count']} | "
            f"{row['actual_tokens']} | {row['chars']} | {row['chars_per_token']} | "
            f"{row['chars_div4_estimate']} | {row['estimate_error_pct']} |"
        )
    lines += [
        "",
        "## 2. 默认水位 30000/15000 行为",
        "",
        "| key | before_tokens | applied | after_tokens | ratio | target_met | prefix_ok | recent_ok | pairs_ok | refs_ok | idempotent |",
        "|---|---:|---|---:|---:|---|---|---|---|---|---|",
    ]
    for row in report["default_runs"]:
        lines.append(
            f"| {row['key']} | {row['before_tokens']} | {row['applied']} | "
            f"{row['after_tokens']} | {row['compression_ratio']} | {row['target_met']} | "
            f"{row['protected_prefix_unchanged']} | {row['recent_window_unchanged']} | "
            f"{row['tool_pairs_preserved']} | {row['ledger_refs_preserved']} | "
            f"{row['idempotent_on_second_pass']} |"
        )
    rec = report["recommendation"]
    lines += [
        "",
        "## 3. 候选水位扫描与建议",
        "",
        f"- 建议: **trigger={rec['trigger_tokens']} / target={rec['target_tokens']}**",
        f"- 依据: {rec['note']}",
        f"- 通过全部 profile 的候选: {rec['passing_candidates']}",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="上下文压缩 token 水位离线校准")
    parser.add_argument(
        "--out-dir",
        default=str(AI_PYTHON / "evals" / "out"),
        help="输出目录（JSON + Markdown）",
    )
    parser.add_argument(
        "--profiles",
        default="zh_chat,en_code,mixed",
        help="逗号分隔的负载 profile",
    )
    parser.add_argument(
        "--scales",
        default=",".join(str(item) for item in DEFAULT_SCALES),
        help="逗号分隔的目标 token 规模",
    )
    parser.add_argument("--keep-recent", type=int, default=DEFAULT_KEEP_RECENT)
    args = parser.parse_args(argv)
    profiles = tuple(item.strip() for item in args.profiles.split(",") if item.strip())
    scales = tuple(int(item) for item in args.scales.split(",") if item.strip())
    report = calibrate(profiles, scales, args.keep_recent)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "context-watermark-calibration.json"
    md_path = out_dir / "context-watermark-calibration.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md_path.write_text(render_markdown(report), encoding="utf-8")
    rec = report["recommendation"]
    print(
        f"[PASS] tokenizer={report['tokenizer_backend']} "
        f"profiles={len(profiles)} scales={len(scales)} "
        f"recommend=trigger:{rec['trigger_tokens']}/target:{rec['target_tokens']}"
    )
    print(f"json={json_path}")
    print(f"md={md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

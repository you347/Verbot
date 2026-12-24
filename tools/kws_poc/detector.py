"""KWS POC 检测器封装：直接复用生产 LocalKwsWakeDetector，保证 POC 测的就是上线代码。

输出 JSON 行（与报告约定一致）：
    {"keyword": "你好沃博特", "score": 1.0, "timestamp": 12.43, "latency_ms": 18.5, "source": "local_kws"}
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
AI_PYTHON = REPO_ROOT / "ai-python"
for p in (str(AI_PYTHON), str(REPO_ROOT / ".run" / "kws-vendor")):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.services.wake_detectors import (  # noqa: E402
    LocalKwsWakeDetector,
    WakeEvent,
    encode_keywords_for_tokens,
)

__all__ = ["LocalKwsWakeDetector", "WakeEvent", "encode_keywords_for_tokens", "to_poc_json"]


def to_poc_json(ev: WakeEvent) -> str:
    return json.dumps(
        {
            "keyword": ev.keyword,
            "score": round(float(ev.score), 4),
            "timestamp": round(float(ev.timestamp), 3),
            "latency_ms": round(float(ev.latency_ms), 2),
            "source": ev.source,
        },
        ensure_ascii=False,
    )


def build_poc_detector(
    keywords: Sequence[str] = ("你好沃博特",),
    *,
    model_dir: str = "",
    score: float = 1.5,
    threshold: float = 0.25,
) -> LocalKwsWakeDetector:
    mdir = Path(model_dir) if model_dir else REPO_ROOT / ".run" / "kws-models"
    return LocalKwsWakeDetector(
        mdir,
        keywords=tuple(keywords),
        keywords_score=score,
        keywords_threshold=threshold,
    )

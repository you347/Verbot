#!/usr/bin/env python3
"""Verbot 版本清单一致性检查（发布 tag 前必跑）。

检查项：
  1. deploy/version.json 的 schema_version 是否指向存在的基础迁移；
  2. 是否等于 database/migrations 下最新的基础迁移（默认 WARN，--strict 时 FAIL）；
  3. python_min 与 ai-python/environment.yml、ai-python/Dockerfile 的 Python 版本是否一致；
  4. --release-version 给定时，frontend/package.json、desktop tauri.conf.json、
     backend-java/pom.xml 的项目版本必须与 tag 完全一致。

只读文件，不连接任何服务，不打印密钥。
退出码：0 = 通过；1 = 存在 FAIL。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_[A-Za-z0-9][A-Za-z0-9_.-]*\.sql$")
ENV_PYTHON_RE = re.compile(r"^\s*-\s*python\s*=\s*([0-9]+(?:\.[0-9]+)*)\s*$", re.MULTILINE)
DOCKER_PYTHON_RE = re.compile(r"^\s*FROM\s+python:([0-9]+(?:\.[0-9]+)*)", re.MULTILINE)


@dataclass
class CheckResult:
    name: str
    status: str
    detail: str


class Reporter:
    def __init__(self) -> None:
        self.results: list[CheckResult] = []
        self.fails = 0
        self.warns = 0

    def ok(self, name: str, detail: str) -> None:
        self.results.append(CheckResult(name, "OK", detail))

    def warn(self, name: str, detail: str) -> None:
        self.warns += 1
        self.results.append(CheckResult(name, "WARN", detail))

    def fail(self, name: str, detail: str) -> None:
        self.fails += 1
        self.results.append(CheckResult(name, "FAIL", detail))

    def print_summary(self) -> None:
        print()
        print("=== 版本清单检查 ===")
        for result in self.results:
            print(f"[{result.status:<4}] {result.name:<28} {result.detail}")
        print(f"结果: FAIL={self.fails} WARN={self.warns}")


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} 顶层不是 JSON object")
    return data


def latest_base_migration(migrations_dir: Path) -> str | None:
    names: list[str] = []
    if not migrations_dir.is_dir():
        return None
    for path in migrations_dir.iterdir():
        if not path.is_file() or path.suffix != ".sql":
            continue
        if path.stem.endswith("_rollback"):
            continue
        if MIGRATION_RE.match(path.name):
            names.append(path.stem)
    return max(names) if names else None


def read_pom_version(path: Path) -> str | None:
    tree = ET.parse(path)
    root = tree.getroot()
    return root.findtext("{*}version")


def read_environment_python(path: Path) -> str | None:
    if not path.is_file():
        return None
    match = ENV_PYTHON_RE.search(path.read_text(encoding="utf-8", errors="replace"))
    return match.group(1) if match else None


def read_dockerfile_python(path: Path) -> str | None:
    if not path.is_file():
        return None
    match = DOCKER_PYTHON_RE.search(path.read_text(encoding="utf-8", errors="replace"))
    return match.group(1) if match else None


def normalize_version(value: str | None) -> str:
    if not value:
        return ""
    return value.strip().lstrip("vV")


def check(args: argparse.Namespace) -> int:
    reporter = Reporter()

    version_path = REPO_ROOT / "deploy" / "version.json"
    migrations_dir = REPO_ROOT / "database" / "migrations"

    try:
        manifest = read_json(version_path)
    except Exception as exc:
        reporter.fail("deploy/version.json", f"读取失败: {exc}")
        reporter.print_summary()
        return 1

    schema_version = str(manifest.get("schema_version") or "").strip()
    contract_version = str(manifest.get("contract_version") or "").strip()
    python_min = normalize_version(str(manifest.get("python_min") or ""))

    latest = latest_base_migration(migrations_dir)
    if not schema_version:
        reporter.fail("schema_version", "deploy/version.json 缺失该字段")
    elif not (migrations_dir / f"{schema_version}.sql").is_file():
        reporter.fail("schema_version", f"找不到对应的基础迁移 {schema_version}.sql")
    elif latest and schema_version != latest:
        detail = f"schema_version={schema_version}，最新基础迁移={latest}"
        if args.strict:
            reporter.fail("schema_version", detail)
        else:
            reporter.warn("schema_version", detail)
    else:
        reporter.ok("schema_version", schema_version)

    if contract_version:
        reporter.ok("contract_version", contract_version)
    else:
        reporter.fail("contract_version", "deploy/version.json 缺失该字段")

    environment_python = read_environment_python(REPO_ROOT / "ai-python" / "environment.yml")
    docker_python = read_dockerfile_python(REPO_ROOT / "ai-python" / "Dockerfile")

    if not python_min:
        reporter.fail("python_min", "deploy/version.json 缺失该字段")
    else:
        if environment_python and normalize_version(environment_python) != python_min:
            reporter.warn(
                "python_min",
                f"version.json={python_min}，environment.yml={environment_python}",
            )
        elif environment_python:
            reporter.ok("python_min", f"{python_min}（environment.yml 一致）")
        else:
            reporter.warn("python_min", f"{python_min}（environment.yml 未找到 python 声明）")

        if docker_python and normalize_version(docker_python) != python_min:
            reporter.warn(
                "python_min",
                f"version.json={python_min}，Dockerfile={docker_python}",
            )
        elif docker_python:
            reporter.ok("python_min", f"{python_min}（Dockerfile 一致）")

    versions: dict[str, str | None] = {}
    try:
        versions["frontend/package.json"] = str(
            read_json(REPO_ROOT / "frontend" / "package.json").get("version") or ""
        ) or None
    except Exception as exc:
        reporter.fail("frontend/package.json", f"读取失败: {exc}")

    try:
        desktop = read_json(REPO_ROOT / "desktop" / "src-tauri" / "tauri.conf.json")
        desktop_version = desktop.get("version")
        if not desktop_version and isinstance(desktop.get("package"), dict):
            desktop_version = desktop["package"].get("version")
        versions["desktop/src-tauri/tauri.conf.json"] = str(desktop_version or "") or None
    except Exception as exc:
        reporter.fail("desktop tauri.conf.json", f"读取失败: {exc}")

    try:
        versions["backend-java/pom.xml"] = read_pom_version(REPO_ROOT / "backend-java" / "pom.xml")
    except Exception as exc:
        reporter.fail("backend-java/pom.xml", f"读取失败: {exc}")

    if args.release_version:
        expected = normalize_version(args.release_version)
        for name, value in versions.items():
            actual = normalize_version(value)
            if actual == expected:
                reporter.ok(name, expected)
            else:
                reporter.fail(name, f"期望 {expected}，实际 {value or '缺失'}")
    else:
        rendered = "，".join(f"{name}={value or '缺失'}" for name, value in versions.items())
        reporter.warn("app_version", f"未指定 --release-version；当前 {rendered}")

    reporter.print_summary()
    return 1 if reporter.fails else 0


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # pragma: no cover - 非标准流
        pass

    parser = argparse.ArgumentParser(description="Verbot 版本清单一致性检查")
    parser.add_argument(
        "--release-version",
        default="",
        help="发布 tag 版本（可带 v 前缀）；给定时要求三端版本完全一致",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="schema_version 落后于最新迁移时按 FAIL 处理",
    )
    return check(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())

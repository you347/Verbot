#!/usr/bin/env python3
"""R-06 最小契约一致性检查（不引入新依赖，不启动服务）。

检查范围（刻意保持"最小集"，不做完整 OpenAPI linter）：
  1. contracts/openapi/python-internal.yaml、python-voice.yaml 的
     components.schemas 必填字段，必须在 ai-python/app/schemas/*.py 的同名
     Pydantic 模型里存在；
  2. 上述两份契约声明的 (method, path)，必须在 ai-python/app/routers/*.py
     的路由装饰器里存在；
  3. 反向漂移（代码有、契约没有；或契约可选字段代码没有）只 WARN，不失败，
     以便 Batch 1 并行开发期间不被"契约未同步"误伤。

约束：
  - PyYAML 不可用时整体 WARN 跳过（退出码 0），由 CI 决定是否安装；
  - java-api.yaml 的 schema 为 Java DTO（camelCase），本脚本不做跨语言字段对照；
  - 只读文件，不 import app（避免触发 .env / 服务连接）。

退出码：0 = 通过（允许 WARN）；1 = 存在 FAIL。
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

try:  # Windows 控制台默认 GBK，显式 UTF-8 避免中文输出炸掉 CI 日志
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover - 老 Python/非标准流
    pass

PY_SCHEMA_DIR = Path("ai-python") / "app" / "schemas"
PY_ROUTER_DIR = Path("ai-python") / "app" / "routers"
CONTRACT_DIR = Path("contracts") / "openapi"
PY_CONTRACTS = ("python-internal.yaml", "python-voice.yaml")
# 每份契约的"反向漂移"统计范围：(包含前缀, 排除前缀)。
# 避免 internal 契约把 voice 路由误报为"未写入契约"。
CONTRACT_SCOPES = {
    "python-internal.yaml": ("/api/v1/", "/api/v1/voice/"),
    "python-voice.yaml": ("/api/v1/voice/", None),
}
HTTP_METHODS = {"get", "post", "put", "delete", "patch", "head", "options"}


class Reporter:
    def __init__(self) -> None:
        self.fails = 0
        self.warns = 0

    def ok(self, message: str) -> None:
        print(f"[OK]   {message}")

    def warn(self, message: str) -> None:
        self.warns += 1
        print(f"[WARN] {message}")

    def fail(self, message: str) -> None:
        self.fails += 1
        print(f"[FAIL] {message}")

    def info(self, message: str) -> None:
        print(f"[INFO] {message}")


def load_yaml(path: Path):
    """返回 (document, error)。PyYAML 缺失与解析失败分开报告。"""
    try:
        import yaml  # noqa: PLC0415 - 延迟导入，缺失时只 WARN
    except ImportError:
        return None, "PyYAML 不可用"
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")), None
    except Exception as exc:  # noqa: BLE001 - 交给调用方分类
        return None, f"YAML 解析失败: {exc}"


def collect_pydantic_classes(schema_dir: Path, reporter: Reporter) -> dict[str, tuple[str, list[str]]]:
    """收集 Pydantic 模型名 -> (文件名, 直接声明字段名列表)。"""
    classes: dict[str, tuple[str, list[str]]] = {}
    if not schema_dir.is_dir():
        reporter.fail(f"目录不存在: {schema_dir}")
        return classes

    for path in sorted(schema_dir.glob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            reporter.fail(f"{path} 语法错误: {exc}")
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            fields: list[str] = []
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                    fields.append(stmt.target.id)
            if not fields:
                continue
            if node.name in classes:
                reporter.warn(
                    f"同名 Pydantic 模型重复定义: {node.name} "
                    f"({classes[node.name][0]} / {path.name})，以后者为准"
                )
            classes[node.name] = (path.name, fields)
    return classes


def _router_prefix(node: ast.Assign) -> tuple[str, str] | None:
    """识别 `name = APIRouter(prefix="/x")`，返回 (变量名, 前缀)。"""
    if not isinstance(node.value, ast.Call):
        return None
    func = node.value.func
    if not (isinstance(func, ast.Name) and func.id == "APIRouter"):
        return None
    if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
        return None
    prefix = ""
    for keyword in node.value.keywords:
        if keyword.arg == "prefix" and isinstance(keyword.value, ast.Constant):
            prefix = str(keyword.value.value)
    return node.targets[0].id, prefix


def collect_python_routes(router_dir: Path, reporter: Reporter) -> set[tuple[str, str]]:
    """收集 FastAPI 路由 (method, path)，供契约路径对照。"""
    routes: set[tuple[str, str]] = set()
    if not router_dir.is_dir():
        reporter.fail(f"目录不存在: {router_dir}")
        return routes

    # 2026-12-21：router_dir 支持拆分包（如 app/routers/internal/*.py）：递归扫描，
    # 共享 router 的前缀定义集中在 common.py，需要跨文件汇总前缀映射。
    parsed: list[Tuple[Path, ast.Module]] = []
    for path in sorted(p for p in router_dir.rglob("*.py") if "__pycache__" not in p.parts):
        try:
            parsed.append((path, ast.parse(path.read_text(encoding="utf-8"))))
        except SyntaxError as exc:
            reporter.fail(f"{path} 语法错误: {exc}")
    global_prefixes: dict[str, str] = {}
    for _path, tree in parsed:
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                found = _router_prefix(node)
                if found is not None:
                    global_prefixes.setdefault(found[0], found[1])
    for _path, tree in parsed:
        prefixes: dict[str, str] = dict(global_prefixes)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                found = _router_prefix(node)
                if found is not None:
                    prefixes[found[0]] = found[1]
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                if not (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr in HTTP_METHODS
                    and isinstance(decorator.func.value, ast.Name)
                    and decorator.args
                    and isinstance(decorator.args[0], ast.Constant)
                ):
                    continue
                prefix = prefixes.get(decorator.func.value.id, "")
                routes.add((decorator.func.attr, prefix + str(decorator.args[0].value)))
    return routes


def check_contract(
    contract_path: Path,
    classes: dict[str, tuple[str, list[str]]],
    routes: set[tuple[str, str]],
    reporter: Reporter,
) -> None:
    document, error = load_yaml(contract_path)
    if error == "PyYAML 不可用":
        reporter.warn("PyYAML 不可用，契约字段/路径检查跳过（pip install pyyaml 后自动启用）")
        return
    if error is not None:
        reporter.fail(f"{contract_path}: {error}")
        return
    if not isinstance(document, dict):
        reporter.fail(f"{contract_path}: 顶层不是 OpenAPI 对象")
        return

    name = contract_path.name
    reporter.info(f"契约: {contract_path}")

    # ---------- 1) schema 必填字段 -> Pydantic 字段 ----------
    schemas = (document.get("components") or {}).get("schemas") or {}
    for schema_name, schema in schemas.items():
        if not isinstance(schema, dict):
            continue
        properties = schema.get("properties")
        if not isinstance(properties, dict) or not properties:
            reporter.info(f"{name}: schema {schema_name} 无内联 properties，跳过字段对照")
            continue
        if schema_name not in classes:
            reporter.warn(f"{name}: schema {schema_name} 未找到同名 Pydantic 模型，跳过字段对照")
            continue

        module, code_fields = classes[schema_name]
        required = schema.get("required") or []
        missing_required = [field for field in required if field not in code_fields]
        if missing_required:
            reporter.fail(
                f"{name}: {schema_name} 必填字段在 {module} 中缺失: "
                + ", ".join(missing_required)
            )
        else:
            reporter.ok(f"{name}: {schema_name} 必填字段与 {module} 一致")

        missing_in_code = [
            field for field in properties if field not in code_fields and field not in required
        ]
        if missing_in_code:
            reporter.warn(
                f"{name}: {schema_name} 可选字段在 {module} 中未声明: "
                + ", ".join(missing_in_code)
            )
        extra_in_code = [field for field in code_fields if field not in properties]
        if extra_in_code:
            reporter.warn(
                f"{name}: {schema_name} 代码字段未写入契约（additive 待补）: "
                + ", ".join(extra_in_code)
            )

    # ---------- 2) 契约路径 -> FastAPI 路由 ----------
    paths = document.get("paths") or {}
    contract_routes: set[tuple[str, str]] = set()
    for route_path, operations in paths.items():
        if not isinstance(operations, dict):
            continue
        for method in operations:
            if method.lower() in HTTP_METHODS:
                contract_routes.add((method.lower(), route_path))

    missing_routes = sorted(contract_routes - routes)
    for method, route_path in missing_routes:
        reporter.fail(f"{name}: 契约路径未在 FastAPI 路由中找到: {method.upper()} {route_path}")
    if not missing_routes:
        reporter.ok(f"{name}: {len(contract_routes)} 条契约路径均在 FastAPI 路由中")

    extra_routes = sorted(routes - contract_routes)
    scope_include, scope_exclude = CONTRACT_SCOPES.get(name, ("", None))
    if scope_include:
        extra_routes = [
            (method, route_path)
            for method, route_path in extra_routes
            if route_path.startswith(scope_include)
            and (scope_exclude is None or not route_path.startswith(scope_exclude))
        ]
    if extra_routes:
        shown = ", ".join(f"{method.upper()} {route_path}" for method, route_path in extra_routes[:12])
        more = "" if len(extra_routes) <= 12 else f" ...(+{len(extra_routes) - 12})"
        reporter.warn(
            f"{name}: 代码路由未写入该契约（additive 待补，或属于其他契约）: {shown}{more}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Verbot 最小契约一致性检查")
    parser.add_argument(
        "--root",
        default=str(Path(__file__).resolve().parents[1]),
        help="仓库根目录（默认取脚本上一级）",
    )
    args = parser.parse_args()
    root = Path(args.root).resolve()

    reporter = Reporter()
    reporter.info(f"root = {root}")

    classes = collect_pydantic_classes(root / PY_SCHEMA_DIR, reporter)
    routes = collect_python_routes(root / PY_ROUTER_DIR, reporter)

    for contract_name in PY_CONTRACTS:
        check_contract(root / CONTRACT_DIR / contract_name, classes, routes, reporter)

    reporter.info(
        "java-api.yaml 的 schema 为 Java DTO（camelCase），本最小实现只做 Python 侧字段对照；"
        "Java DTO 字段对照留给 W6 后续卡"
    )

    print()
    print(f"结果: FAIL={reporter.fails} WARN={reporter.warns}")
    return 1 if reporter.fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
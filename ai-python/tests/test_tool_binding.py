"""R-13 · Office/DayMind 工具绑定（skills 种子 / 迁移 / registry 差集）

覆盖
----
- ``registry.expected_skill_codes()`` 与 ``database/seed.sql`` 的 skills 清单差集为 0；
- ``seed.sql`` / ``2026-11-28_tool_bindings.sql`` / ``seed-daymind-skills.sql``
  同一 ``skill_code`` 的名称/描述/参数/phase/is_active 一致（防脚本间漂移）；
- ``phase`` 与 registry ``ToolSpec.phase`` 一致（A2-09），且全部 is_active=1；
- 迁移幂等标记（skills ``ON DUPLICATE KEY UPDATE`` + 绑定 ``INSERT IGNORE``），
  只补 demo/默认 Agent、不 DELETE/UPDATE 既有绑定；
- 迁移/回滚的真实幂等（可选临时库；默认 skip，需显式设置
  ``VERBOT_TOOL_BINDING_MYSQL_DSN``，形如
  ``host=127.0.0.1;port=3306;user=r13;password=***``）。

运行方式
--------
    cd ai-python
    NO_PROXY= no_proxy= py -3.14 -m pytest tests/test_tool_binding.py -q
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = AI_PYTHON_DIR.parent
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.tools.registry import (  # noqa: E402
    _BUILTIN_TOOLS,
    expected_skill_codes,
    get_tool_registry,
    skill_binding_gaps,
)

SEED_SQL = REPO_ROOT / "database" / "seed.sql"
DEMO_SEED_SQL = REPO_ROOT / "database" / "demo" / "seed-demo.sql"
DAYMIND_SEED_SQL = REPO_ROOT / "database" / "seed-daymind-skills.sql"
MIGRATION_SQL = REPO_ROOT / "database" / "migrations" / "2026-11-28_tool_bindings.sql"
ROLLBACK_SQL = REPO_ROOT / "database" / "migrations" / "2026-11-28_tool_bindings_rollback.sql"

OFFICE_CODES = {"office_docx_write", "office_xlsx_write", "office_read"}
DAYMIND_CODES = {
    "daymind_query_schedule",
    "daymind_create_task",
    "daymind_update_task",
    "daymind_delete_task",
    "daymind_create_habit",
    "daymind_check_habit",
    "daymind_due_reminders",
}
R13_CODES = OFFICE_CODES | DAYMIND_CODES

#: 匹配 seed 风格的 skills 行：('code', 'name', 'desc', 'params', 'P1', 1)
_SKILL_ROW_RE = re.compile(
    r"\(\s*'([a-z0-9_]+)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,"
    r"\s*'(P\d)'\s*,\s*([01])\s*\)",
    re.S,
)


@dataclass(frozen=True)
class SkillRow:
    code: str
    name: str
    description: str
    parameters: str
    phase: str
    is_active: int


def _parse_skill_rows(path: Path) -> dict[str, SkillRow]:
    rows: dict[str, SkillRow] = {}
    # 迁移用 SET @x := IF(..., 'INSERT ... ''literal'' ...') 包裹动态 SQL，
    # 字符串内的单引号按 MySQL 规则写成两个单引号；先还原再匹配。
    text = path.read_text(encoding="utf-8").replace("''", "'")
    for match in _SKILL_ROW_RE.finditer(text):
        row = SkillRow(
            code=match.group(1),
            name=match.group(2),
            description=match.group(3),
            parameters=match.group(4),
            phase=match.group(5),
            is_active=int(match.group(6)),
        )
        assert row.code not in rows, f"{path.name} 中 {row.code} 重复登记"
        rows[row.code] = row
    return rows


def _strip_sql_comments(sql: str) -> str:
    """去掉 ``--`` 行注释（保持 MySQL 语义近似），用于「不得出现 DELETE」类断言。"""
    return "\n".join(line.split("--", 1)[0] for line in sql.splitlines())


def _binding_in_codes(sql: str) -> set[str]:
    """提取所有 ``skill_code IN (...)`` 清单里的 code（用于校验绑定覆盖面）。"""
    codes: set[str] = set()
    for block in re.findall(r"skill_code\s+IN\s*\((.*?)\)", sql, re.S):
        codes |= set(re.findall(r"'([a-z0-9_]+)'", block))
    return codes


# ---------------------------------------------------------------------------
# registry 纯函数
# ---------------------------------------------------------------------------


class TestRegistryHelpers:
    def test_expected_codes_equal_builtin_specs(self) -> None:
        assert expected_skill_codes() == tuple(spec.code for spec in _BUILTIN_TOOLS)
        assert len(expected_skill_codes()) == 33  # 原 30 + 桌宠 3（emote/say/move；动作已下线）

    def test_gaps_zero_when_catalog_complete(self) -> None:
        assert skill_binding_gaps(expected_skill_codes()) == []

    def test_gaps_reports_missing_office_and_daymind_sorted(self) -> None:
        present = set(expected_skill_codes()) - R13_CODES
        assert skill_binding_gaps(present) == sorted(R13_CODES)

    def test_gaps_ignores_blank_duplicates_and_unknown_codes(self) -> None:
        noisy = [*expected_skill_codes(), "", "  ", "not_a_tool", "file_read"]
        assert skill_binding_gaps(noisy) == []

    def test_gaps_accepts_generator_and_empty(self) -> None:
        assert skill_binding_gaps(iter(expected_skill_codes())) == []
        assert skill_binding_gaps([]) == sorted(expected_skill_codes())

    def test_gaps_is_pure_and_does_not_touch_registry(self) -> None:
        before = {spec.code for spec in get_tool_registry().list_all()}
        skill_binding_gaps(["file_read"])
        after = {spec.code for spec in get_tool_registry().list_all()}
        assert before == after


# ---------------------------------------------------------------------------
# seed 清单 vs registry
# ---------------------------------------------------------------------------


class TestSeedCatalog:
    def test_seed_codes_match_registry_exactly(self) -> None:
        seed_rows = _parse_skill_rows(SEED_SQL)
        assert set(seed_rows) == set(expected_skill_codes())
        assert skill_binding_gaps(seed_rows) == []
        assert len(seed_rows) == 33

    def test_seed_phase_and_active_match_registry(self) -> None:
        seed_rows = _parse_skill_rows(SEED_SQL)
        spec_by_code = {spec.code: spec for spec in _BUILTIN_TOOLS}
        for code, row in seed_rows.items():
            assert row.phase == spec_by_code[code].phase, f"{code} phase 漂移"
            assert row.is_active == 1, f"{code} 应登记为可用"

    def test_seed_parameters_are_valid_json(self) -> None:
        for code, row in _parse_skill_rows(SEED_SQL).items():
            parsed = json.loads(row.parameters)
            assert isinstance(parsed, dict) and parsed, f"{code} parameters 非对象"

    def test_seed_contains_office_and_daymind(self) -> None:
        assert R13_CODES <= set(_parse_skill_rows(SEED_SQL))

    def test_daymind_seed_codes_are_subset(self) -> None:
        daymind_rows = _parse_skill_rows(DAYMIND_SEED_SQL)
        assert set(daymind_rows) == DAYMIND_CODES


class TestMigrationCatalog:
    def test_migration_registers_exactly_r13_codes(self) -> None:
        migration_rows = _parse_skill_rows(MIGRATION_SQL)
        assert set(migration_rows) == R13_CODES

    def test_migration_metadata_equals_seed(self) -> None:
        """迁移与 seed 的同 code 行逐字段一致，避免两个入口产生漂移。"""
        seed_rows = _parse_skill_rows(SEED_SQL)
        for code, row in _parse_skill_rows(MIGRATION_SQL).items():
            assert row == seed_rows[code], f"{code} 迁移与 seed 不一致"

    def test_migration_daymind_rows_equal_daymind_seed(self) -> None:
        daymind_rows = _parse_skill_rows(DAYMIND_SEED_SQL)
        for code, row in _parse_skill_rows(MIGRATION_SQL).items():
            if code in DAYMIND_CODES:
                assert row == daymind_rows[code], f"{code} 与 seed-daymind-skills 不一致"


# ---------------------------------------------------------------------------
# 迁移/绑定纪律（静态）
# ---------------------------------------------------------------------------


class TestBindingDiscipline:
    def test_seed_demo_agent_binds_all_tools(self) -> None:
        # demo 账号与 Agent 绑定已从 seed.sql 拆到 demo/seed-demo.sql（发布包不带默认账号）
        demo_sql = DEMO_SEED_SQL.read_text(encoding="utf-8")
        demo_body = _strip_sql_comments(demo_sql)
        assert "INSERT IGNORE INTO agent_tools" in demo_body
        assert "JOIN tools t ON t.is_active = 1" in demo_body
        assert "username = 'demo'" in demo_sql and "a.name = '百炼助手'" in demo_sql
        # 新语义：工具全量绑定，不再逐个工具编码枚举
        assert "INSERT INTO skills (skill_code" in _strip_sql_comments(
            SEED_SQL.read_text(encoding="utf-8")
        )  # 工作流技能仍走独立关联表

    def test_migration_binds_r13_codes_to_demo_default_agent(self) -> None:
        # 迁移把绑定 SQL 包在动态 SQL 字符串里，单引号按 MySQL 规则成对转义
        sql = MIGRATION_SQL.read_text(encoding="utf-8").replace("''", "'")
        assert _binding_in_codes(_strip_sql_comments(sql)) == R13_CODES
        assert "INSERT IGNORE INTO agent_skills" in sql
        assert "username = 'demo'" in sql and "a.name = '百炼助手'" in sql

    def test_migration_never_deletes_or_updates_agent_bindings(self) -> None:
        body = _strip_sql_comments(MIGRATION_SQL.read_text(encoding="utf-8"))
        assert not re.search(r"\bDELETE\b", body, re.I)
        assert not re.search(r"UPDATE\s+agent_skills", body, re.I)
        assert "INSERT IGNORE INTO agent_skills" in body

    def test_migration_skills_upsert_is_idempotent(self) -> None:
        body = _strip_sql_comments(MIGRATION_SQL.read_text(encoding="utf-8"))
        assert re.search(r"ON\s+DUPLICATE\s+KEY\s+UPDATE", body, re.I)
        for column in ("name", "description", "parameters", "phase", "is_active"):
            assert re.search(rf"\b{column}\s*=\s*VALUES\(", body, re.I), column

    def test_rollback_removes_bindings_but_protects_referenced_skills(self) -> None:
        body = _strip_sql_comments(ROLLBACK_SQL.read_text(encoding="utf-8"))
        assert "DELETE ak" in body
        assert "ak.skill_id IS NULL" in body  # 仍被引用（用户自定义绑定）的技能不删
        assert _binding_in_codes(body) == R13_CODES


# ---------------------------------------------------------------------------
# 迁移幂等（可选临时库；默认 skip）
# ---------------------------------------------------------------------------

_MYSQL_DSN = os.environ.get("VERBOT_TOOL_BINDING_MYSQL_DSN", "").strip()
_DDL = """
CREATE TABLE users (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  username VARCHAR(50) NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_users_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE agent_configs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id BIGINT UNSIGNED NOT NULL,
  name VARCHAR(50) NOT NULL,
  is_deleted TINYINT NOT NULL DEFAULT 0,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE skills (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  skill_code VARCHAR(30) NOT NULL COLLATE utf8mb4_bin,
  name VARCHAR(50) NOT NULL,
  description VARCHAR(500) NOT NULL,
  parameters JSON DEFAULT NULL,
  phase VARCHAR(10) NOT NULL,
  is_active TINYINT NOT NULL DEFAULT 1,
  PRIMARY KEY (id),
  UNIQUE KEY uk_skills_skill_code (skill_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE agent_skills (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  agent_id BIGINT UNSIGNED NOT NULL,
  skill_id BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_agent_skills_agent_id_skill_id (agent_id, skill_id),
  CONSTRAINT fk_as_agent FOREIGN KEY (agent_id) REFERENCES agent_configs (id) ON DELETE CASCADE,
  CONSTRAINT fk_as_skill FOREIGN KEY (skill_id) REFERENCES skills (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
INSERT INTO users (id, username) VALUES (1, 'demo'), (2, 'alice');
INSERT INTO agent_configs (id, user_id, name, is_deleted) VALUES
  (1, 1, '百炼助手', 0), (2, 2, 'alice-agent', 0);
INSERT INTO skills (skill_code, name, description, parameters, phase, is_active)
  VALUES ('file_search', '文件搜索', '既有技能', '{"path":"string"}', 'P1', 1);
INSERT INTO agent_skills (agent_id, skill_id)
  SELECT 1, id FROM skills WHERE skill_code = 'file_search';
"""


def _split_statements(sql: str) -> list[str]:
    body = _strip_sql_comments(sql)
    return [stmt.strip() for stmt in body.split(";") if stmt.strip()]


def _apply_migration(conn: object, sql: str) -> None:
    with conn.cursor() as cur:  # type: ignore[attr-defined]
        for statement in _split_statements(sql):
            cur.execute(statement)


@pytest.mark.skipif(
    not _MYSQL_DSN,
    reason="需 VERBOT_TOOL_BINDING_MYSQL_DSN 指向独立临时 MySQL（不会使用 3307 共享库）",
)
class TestMigrationIdempotencyLive:
    """真实临时库幂等（默认 skip；仅在显式提供独立 DSN 时运行）。"""

    @staticmethod
    def _connect():  # noqa: ANN205 - 简单工厂
        pymysql = pytest.importorskip("pymysql")
        config = dict(
            item.split("=", 1) for item in _MYSQL_DSN.split(";") if item.strip()
        )
        config.setdefault("charset", "utf8mb4")
        config["port"] = int(config.get("port", 3306))
        return pymysql.connect(**config, autocommit=True)

    def test_migration_and_rollback_are_idempotent(self) -> None:
        conn = self._connect()
        schema = f"verbot_r13_it_{uuid.uuid4().hex[:8]}"
        try:
            with conn.cursor() as cur:
                cur.execute(f"CREATE DATABASE `{schema}` CHARACTER SET utf8mb4")
            conn.select_db(schema)
            with conn.cursor() as cur:
                for statement in _split_statements(_DDL):
                    cur.execute(statement)

            migration_sql = MIGRATION_SQL.read_text(encoding="utf-8")
            _apply_migration(conn, migration_sql)
            _apply_migration(conn, migration_sql)  # 第二次执行 = 幂等验证

            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM skills WHERE skill_code IN (%s)" % ",".join(["%s"] * len(R13_CODES)), tuple(R13_CODES))
                assert cur.fetchone()[0] == len(R13_CODES)
                cur.execute("SELECT COUNT(*) FROM skills")
                assert cur.fetchone()[0] == 1 + len(R13_CODES)  # 无重复行
                cur.execute(
                    "SELECT COUNT(*) FROM agent_skills ak JOIN agent_configs a ON a.id=ak.agent_id "
                    "JOIN skills s ON s.id=ak.skill_id "
                    "WHERE a.id=1 AND s.skill_code IN (%s)" % ",".join(["%s"] * len(R13_CODES)),
                    tuple(R13_CODES),
                )
                assert cur.fetchone()[0] == len(R13_CODES)
                cur.execute(
                    "SELECT COUNT(*) FROM agent_skills ak JOIN skills s ON s.id=ak.skill_id "
                    "WHERE ak.agent_id=2 AND s.skill_code LIKE 'daymind%'"
                )
                assert cur.fetchone()[0] == 0  # 不给非默认 Agent 强绑

            # 用户/其它 Agent 自定义绑定：迁移不改；回滚也不得级联删除被引用的技能
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT IGNORE INTO agent_skills (agent_id, skill_id) "
                    "SELECT 2, id FROM skills WHERE tool_code='office_read'"
                )
            _apply_migration(conn, migration_sql)  # 再跑一次仍不删自定义绑定
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) FROM agent_skills ak JOIN skills s ON s.id=ak.skill_id "
                    "WHERE ak.agent_id=2 AND s.tool_code='office_read'"
                )
                assert cur.fetchone()[0] == 1

            rollback_sql = ROLLBACK_SQL.read_text(encoding="utf-8")
            _apply_migration(conn, rollback_sql)
            _apply_migration(conn, rollback_sql)  # 回滚同样幂等
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) FROM agent_skills ak JOIN agent_configs a ON a.id=ak.agent_id "
                    "JOIN skills s ON s.id=ak.skill_id WHERE a.id=1 AND s.skill_code IN (%s)"
                    % ",".join(["%s"] * len(R13_CODES)),
                    tuple(R13_CODES),
                )
                assert cur.fetchone()[0] == 0  # demo 绑定已移除
                cur.execute(
                    "SELECT COUNT(*) FROM skills WHERE tool_code='office_read'"
                )
                assert cur.fetchone()[0] == 1  # 仍被 alice-agent 引用 → 保留
                cur.execute(
                    "SELECT COUNT(*) FROM skills WHERE tool_code='office_docx_write'"
                )
                assert cur.fetchone()[0] == 0  # 无引用 → 回滚删除
        finally:
            with conn.cursor() as cur:
                cur.execute(f"DROP DATABASE IF EXISTS `{schema}`")
            conn.close()
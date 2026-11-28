# R-06 · 最小 CI 门禁（本地权威脚本 + Gitee Go）

- 依据：`doc/audit_2026-11-27/99-final-audit-report.md` A6a-02/A6a-03/A6a-10/A6b-30；`10-remediation-upgrade-plan.md` v1.1 W6.1；远端 `origin=https://gitee.com/ye-jun-hao55/verbot.git`。
- 基线：master `79575f4`；Batch 1；**最可并行卡（只读代码）**。
- 角色：DevOps / 测试工程师。
- 依赖：无；但 R-02/R-07 新增的契约测试应自动被脚本拾取（用目录扫描，不写死文件名）。

## 1. 目标

建立"任何 Agent 提交前都能一条命令跑完"的最低门禁，且不依赖运行中的服务：

1. **本地权威脚本** `scripts/ci.ps1`：Python 单测（排除 live/e2e）、Java 单测、前端 type-check + vitest、契约一致性、密钥扫描、迁移顺序检查。
2. **Gitee Go 包装** `.workflow/ci.yml`：调用同一脚本（Windows runner），不在 YAML 里复制命令。
3. **pytest 分层**：`unit/integration/live/e2e` markers，默认 CI 只跑 unit+integration（需服务的自动 skip 并计数）。
4. **15 分钟预算**：Java 编译/测试与前端构建可缓存；超时明确失败。
5. **不掩盖已知 flake**：`wake` 时序测试按既有约定披露/标记，不修、不静默跳过。

### 非目标（硬边界）

- 不做 CD/部署、不做镜像构建、不做覆盖率门禁（W6.3/W7 另卡）。
- 不改业务代码/测试逻辑（仅新增 markers 配置与 CI 脚本；测试文件只允许加 marker，不改断言）。
- 不引入 GitHub Actions（可留镜像目录，但以 Gitee Go 为准）。
- 不跑需要 MySQL/Redis/8000/8082/5175 的用例；不启动/重启服务。

## 2. 现状与证据

- 仓库无 `.github/`、`.workflow/`、`Jenkinsfile`、`.gitlab-ci.yml`；仅 7 个手工 `scripts/verify-*.ps1`。
- Python 1853 用例（`pytest --collect-only`）；Java 99 测试类；前端 41 vitest spec（A6a-10）。
- `ai-python` 无 `pytest.ini`/`pyproject.toml` markers；无覆盖率配置。
- 已知时序 flake：`tests/test_wake*.py`（历史记录；只披露，不修）。
- 依赖未锁：`requirements.txt` 仅 2 处 `==`；前端有 `package-lock.json`；Java `pom.xml` 有版本。

## 3. 改动设计

### 3.1 `scripts/ci.ps1`

参数：`-Fast`（默认）、`-Full`、`-SkipJava`、`-SkipFrontend`、`-TimeoutMinutes 15`。

步骤（任一失败即非零退出）：

1. **环境自检**：`python --version`（3.13/3.14 均可，记录）、`java -version`（21）、`node --version`（20+）；打印版本，不通过则失败。
2. **契约检查**：
   - `python scripts/check_contracts.py`（新增；解析 `contracts/openapi/*.yaml` + Python Pydantic + Java DTO 字段存在性；最小实现：OpenAPI `components.schemas` 与 `ai-python/app/schemas/*.py` 字段名对照；不引入新依赖，用 PyYAML 若已装，否则跳过并 WARN）。
   - `git diff --check`（空白/冲突标记）。
3. **密钥扫描**：`gitleaks detect --no-git --redact`（若未安装，回退 PowerShell 正则扫描 `sk-[A-Za-z0-9]{16,}`、`DASHSCOPE_API_KEY=`、`INTERNAL_KEY=` 等；**不打印命中值**）。新增 `.gitleaks.toml` 排除 `node_modules/.venv/target/doc/node_modules`。
4. **Python**：`pytest -m "not live and not e2e" -q --maxfail=1`（工作目录 `ai-python`；`--timeout` 可用 pytest-timeout，未装则不加）。
5. **Java**：`mvn -q -f backend-java/pom.xml test`（`-DskipTests=false`；JDK21）。
6. **前端**：`npm --prefix frontend run type-check`、`npm --prefix frontend run type-check:tests`、`npm --prefix frontend run test:run -- --reporter=dot`。
7. **迁移检查**：`scripts/check_migrations.ps1`（新增；校验 `database/migrations/*.sql` 成对 rollback、文件名日期递增、根目录只有 schema.sql/seed.sql）。
8. **汇总**：输出各步骤耗时；总耗时 > `TimeoutMinutes` → 失败。

### 3.2 `ai-python/pytest.ini`

```ini
[pytest]
markers =
  unit: 纯内存/无外部依赖
  integration: 进程内集成（TestClient/fake）
  live: 需要真实 8000/8082/5175/3307/6380
  e2e: 真 LLM/真浏览器/真壳
```
- 现有测试不加 marker 默认按 unit 处理；对已知需要服务的文件加 `pytestmark = pytest.mark.live`（只加标记，不改断言）。
- `addopts = -m "not live and not e2e"` 不在 ini 里写死，避免影响开发者全量跑；由 CI 显式传 `-m`。

### 3.3 `.workflow/ci.yml`（Gitee Go）

```yaml
name: ci
on: [push, pull_request]
jobs:
  ci:
    runs-on: windows-latest   # 若 Gitee Go 语法不同，按平台文档调整
    steps:
      - checkout
      - run: powershell -ExecutionPolicy Bypass -File scripts/ci.ps1 -Fast
```
- 不写密钥；依赖本机缓存；超时 15 分钟。
- 若 Gitee Go 不支持 Windows runner：退回 Linux runner，脚本用 pwsh；Java/Python/Node 步骤不变；Windows 专属测试标记 skip 并计数。

## 4. 可写白名单

- 新增 `scripts/ci.ps1`、`scripts/check_contracts.py`、`scripts/check_migrations.ps1`、`.gitleaks.toml`、`.workflow/ci.yml`。
- 新增 `ai-python/pytest.ini`；`ai-python/tests/**` **只允许加 marker/pytestmark**，不改断言/逻辑。
- `doc/电子规划/ag/report/R-06-报告.md`。
- **不改**：业务源码、`contracts/**`、`database/**`（只读检查）、`frontend/**` 源码与 package.json（type-check 脚本已存在）、`backend-java/**` 源码与 pom。

## 5. 已知陷阱

1. CI 环境没有 MySQL/Redis/8000/8082/5175；任何 `live` 用例必须 skip，否则红。
2. `frontend/package.json` 已有 `test:run`；不要新增依赖/改脚本。
3. Maven 没有 wrapper；用全局 `mvn`，CI 需预装 JDK21+Maven。
4. Gitee Go 的 runner 标签/语法与 GitHub Actions 不同；先查平台文档，YAML 只做包装，不做逻辑。
5. `gitleaks` 未安装时不要失败在"工具缺失"，回退正则扫描并 WARN；密钥命中一律只报文件名:行号，不打印值。
6. `pytest -m` 会排除未标注的 live 测试吗？不会——未标注默认选中；因此必须给需要服务的文件加 `live` marker，否则 CI 仍会连服务。
7. 已知 `wake` 时序 flake：在报告披露；不要修、不要在 CI 里静默 `--ignore` 整个文件（可单独标记 `flaky` 并说明）。
8. Windows PowerShell 的 `mvn`/`npm` 退出码需显式检查；管道命令会吞退出码。
9. 不要在 CI 里跑全量真 E2E/真 LLM；成本与稳定性都不允许。
10. 契约检查先做"字段存在性 + 端点路径"最小集，不要自研完整 OpenAPI linter。

## 6. 验收（V-1..V-5）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | `scripts/ci.ps1 -Fast` 本地跑完 ≤15min，失败即非零退出 | 原始输出+计时 |
| V-2 | Python 默认排除 live/e2e；skip 数打印 | pytest 摘要 |
| V-3 | Java 测试与前端 type-check/vitest 全绿 | 命令输出 |
| V-4 | 密钥扫描能命中测试夹具中的假 key 且不打印值；迁移成对检查通过 | 自测输出 |
| V-5 | Gitee Go 流水线在 push/PR 上触发并绿 | 平台截图/链接 |

## 7. 测试与停手

- 本卡自身验证：先在 master 跑 `-Fast`，记录基线失败项（已知 flake/环境缺失）并分类；不修业务。
- **停手**：需要改业务代码/测试断言才能绿；需要 CI 密钥/外部服务；Gitee Go 权限不可用；15 分钟预算必须靠删测试才能满足。
- 报告含：ci.ps1 输出、基线失败分类、live skip 清单、Gitee Go 配置说明、未实测项。
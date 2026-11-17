# PET-22 报告 · 前端测试类型门禁扩面（E）+ 门禁启用即抓出真实类型错误

- Wave 5 · 主控 inline（与 PET-19/20/21 三卡并行后收尾）· 2026-11-17
- 依据：`doc/电子规划/p4/report/PET-18-报告.md` §8 第 1 条未闭合项（`tests/**` 不在 `vue-tsc` 门禁面，测试文件自身无类型门禁）
- 缺陷来源：PET-18 刻意不改 `tsconfig.json`（卡 §0.4 禁令），把测试类型门禁留作未闭合项；本卡补上，**仍不动 `tsconfig.json`**
- 交付物：`frontend/tsconfig.test.json`（新建）、`frontend/package.json`（仅加 1 条 script）、本报告

## 0. 纪律声明

- **不动 `tsconfig.json`**：主门禁 `type-check`（`vue-tsc --noEmit`，include 仅 `src/**` + `vite.config.ts`）一行未改。本卡用**独立** `tsconfig.test.json` 扩面，两条门禁并存。
- **零新依赖**：`vue-tsc` 已在 devDependencies，`package-lock.json` 零 diff。
- **只修测试文件的类型错误，不碰 src**：门禁启用后抓出的唯一错误在 `tests/silhouette.spec.ts`（PET-20 产出），最小修复归入 PET-20 commit；`frontend/src/**` 本卡零 diff。
- **未起真壳、未重启服务、未读密钥**：本卡纯前端配置，不触发 Vite HMR（`tsconfig.test.json` 不被 app import），不触发 cargo 重建。
- D-3（`hit.rs:56-57` 注释同步）**不在本卡做**：改 Rust 会触发 cargo 重建 → 真壳重启，压到主控「重建真壳 + G-6」步骤统一处理。

## 1. 结论速览

| # | 判据 | 结论 | 一句依据 |
|---|---|---|---|
| E-1 | 测试纳入类型门禁 | **通过** | `tsconfig.test.json` include = 主门禁集合 + `tests/**/*.ts`；`type-check:tests` 真实 EXIT=0 |
| E-2 | 门禁真能抓错（不是摆设） | **通过（抓到真实错误）** | 启用即报 `tests/silhouette.spec.ts(243,35): error TS2352`，vitest 因 esbuild 剥类型不检查而漏过 |
| E-3 | 修复后不回归 | **通过** | 最小修复后 `type-check:tests` EXIT=0、`test:run` 126 passed 不变 |
| E-4 | 主门禁与依赖未被动 | **通过** | `tsconfig.json` 零 diff、`package-lock.json` 零 diff、`src/**` 零 diff |

## 2. 配置原文

`frontend/tsconfig.test.json`（新建）：

```json
{
  "extends": "./tsconfig.json",
  "include": [
    "src/**/*.ts",
    "src/**/*.d.ts",
    "src/**/*.vue",
    "vite.config.ts",
    "tests/**/*.ts"
  ],
  "exclude": ["node_modules", "dist"]
}
```

`frontend/package.json` scripts 增量（仅 1 行）：

```diff
     "type-check": "vue-tsc --noEmit",
+    "type-check:tests": "vue-tsc --noEmit -p tsconfig.test.json",
     "test": "vitest",
```

设计说明：`type-check:tests` 是主门禁的**超集**（src + tests），既钉测试文件类型，也顺带复验 src。主 `type-check` 保持不变，`build` 脚本仍只跑主门禁 + vite build（本卡不改 build，避免把测试类型错误变成构建阻断——测试门禁单独人工/主控触发）。

## 3. 门禁启用即抓出真实类型错误（E-2 的核心价值）

首次跑 `type-check:tests` 原始输出：

```
> verbot-frontend@0.1.0 type-check:tests
> vue-tsc --noEmit -p tsconfig.test.json

tests/silhouette.spec.ts(243,35): error TS2352: Conversion of type 'Rect | null' to type 'Record<string, number>' may be a mistake because neither type sufficiently overlaps with the other. If this was intentional, convert the expression to 'unknown' first.
  Type 'Rect' is not comparable to type 'Record<string, number>'.
    Index signature for type 'string' is missing in type 'Rect'.
```

根因：`silhouette.spec.ts:240` 的 `r = t.tick(0)` 类型是 `Rect | null`；`:241` 的 `expect(r).not.toBeNull()` 是运行时断言，**不做 TS 类型收窄**；`:243` 直接把 `Rect | null` 断言成 `Record<string, number>`，Rect 无字符串索引签名 → TS2352。

**为什么 vitest 没抓到**：vitest 用 esbuild 转译，只剥类型不做类型检查，所以 `test:run` 126 例照绿。这正是 PET-18 §8 第 1 条预言的缺口——测试文件在类型门禁外，类型错误静默存活。本卡启用门禁后立刻暴露。

最小修复（测试文件内，语义不变，按 TS2352 提示先转 unknown）：

```diff
-    for (const v of Object.values(r as Record<string, number>)) {
+    for (const v of Object.values(r as unknown as Record<string, number>)) {
```

归属：该文件是 PET-20（Lane B）产出，修复归入 **PET-20 commit**；本卡（PET-22）只交付门禁配置，不持有该测试文件。

## 4. 修复后复验（真实退出码，不用管道掩盖）

```
$ npm run type-check:tests > /tmp/tctests.log 2>&1; echo "TYPECHECK_TESTS_EXIT=$?"
TYPECHECK_TESTS_EXIT=0
（log 仅脚本头，无 error）

$ npm run test:run > /tmp/vitest.log 2>&1; echo "VITEST_EXIT=$?"
VITEST_EXIT=0
 Test Files  5 passed (5)
      Tests  126 passed (126)
   Duration  688ms
```

5 个 spec：PET-18 的 3 个（pet-emotion-store 50 / emotion-wordlist-parity 15 / safe-zone 16 = 81）+ PET-19 的 pet-task-state + PET-20 的 silhouette（19）= 126。

## 5. 未闭合（不粉饰）

1. **`type-check:tests` 无 CI 入口**：本仓无前端 CI（PET-18 §3 动作 5 明示不配 CI），只能人工/主控触发。最易退化成没人跑——与 PET-18 的 `test:run` 同一风险。后续若立前端 CI，应把 `test:run` + `type-check:tests` 一起纳入。
2. **未并入 `build`**：`build` 仍只跑主 `type-check`。测试类型错误不会阻断生产构建（刻意：测试门禁与构建门禁解耦）。若主控要求测试类型错误也阻断构建，需另议改 build 脚本（本卡未做）。
3. **超集门禁重复检查 src**：`type-check:tests` 会再查一遍 src（主门禁已查）。耗时可接受（vue-tsc 全量约数秒），但语义上冗余；若将来要「只查测试」需把 include 收窄到 `tests/**/*.ts` + `src/**/*.d.ts` 并验证 ambient 类型够用，本卡选超集以求稳。
4. **门禁只抓类型，不抓运行时语义**：TS2352 这类被抓住，但「断言写错但类型合法」仍靠 test:run 的用例覆盖。两道门禁互补，不可互相替代。

## 6. 工作区自查

本卡新增/修改（白名单内）：
- `frontend/tsconfig.test.json`（新建）
- `frontend/package.json`（+1 script 行）
- 本报告

`frontend/src/**`、`tsconfig.json`、`vite.config.ts`、`package-lock.json`、`desktop/**`、`ai-python/**`、`contracts/**` 本卡零 diff。`tests/silhouette.spec.ts` 的类型修复归 PET-20。

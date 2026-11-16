# PET-18 报告 · 前端测试底座（vitest@3.2.4 钉 Vite 5）+ 情绪词表前后端一致性

- Wave 4 · Lane E · 2026-11-16 · **纯测试设施，零被测源码改动**
- 依据：`doc/电子规划/p4/cards/PET-18-TESTBASE.md`（§0 前置事实 / §1 白名单 / §2 禁止 / §3 动作 / §4 验收 / §5 停手）；`doc/电子规划/p4/PET-Wave4-派发说明.md` §1 欠账 #6；`report/PET-14-报告.md` §4.2（本卡要吸收的那条欠账，措辞已核对一致，见下）
- 开工快照：`.run/wave4-E.txt`（开工时 `git status --short` **完全为空** —— Lane A 的 `feat(pet14)` 已落库，§0.8 硬前置满足）
- 交付物：`frontend/package.json` / `frontend/package-lock.json` / `frontend/vitest.config.ts`（新建）/ `frontend/tests/pet-emotion-store.spec.ts`（新建）/ `frontend/tests/emotion-wordlist-parity.spec.ts`（新建）/ `frontend/tests/safe-zone.spec.ts`（新建）/ 本报告

## 0. 纪律声明

- **只动白名单**：7 个路径全部落在卡 §1；`git status --short` 收尾只剩这些（V-8）。
- **被测源码零 diff**：`frontend/src/`、`ai-python/`、`desktop/`、`contracts/` 四个目录 `git diff --stat` 全空（V-4/V-7/V-8 均有原始输出）。V-4 的「删掉 `'谢谢'`」是**临时改坏 + 立即改回**，不是交付改动。
- **未重构被测代码**：`useSafeZone.collectForbidden()` 与 `stores/pet.ts` 原样接受测试，没有为了「好测」抽函数、加导出、改可见性。
- **未碰门禁配置**：`vite.config.ts` / `tsconfig.json` / `src/auto-imports.d.ts` / `src/components.d.ts` 一行未动（`git status` 可证）。
- **未引入禁用依赖**：无 `jsdom`、无 coverage provider、无 `@vitest/ui`、无 Playwright/Vitest-browser；DOM 侧只有 `happy-dom`（卡 §1 明示允许）。
- **未起真壳、未重启任何服务**：Python :8000 / Java :8082 / Vite :5175 / MySQL :3307 / Redis :6380 全程由主控持有，本卡一条用例都不碰（`environment: 'node'` / `happy-dom`，零网络、零 Tauri）。
- **未读密钥**：全程没有访问 `ai-python/.env`；本报告与 `.run/` 里没有任何 token。
- **未碰 `test_wake.py`**，也没有改任何 Python 测试（本卡不跑 pytest，理由见 V-7）。

## 1. 结论速览（V-1 ~ V-8）

| # | 判据 | 结论 | 一句依据 |
|---|---|---|---|
| V-1 | 依赖没把构建链带偏 | **通过** | `npm ls vite vitest` 终态：`vite@5.4.21` 一份（其余全 `deduped`），`vitest@3.2.4`；`npm run type-check` EXIT=0 |
| V-2 | 测试真在跑 | **通过** | `Test Files 3 passed (3)` / `Tests 81 passed (81)` / `Duration 869ms`，不是 `no test files found` |
| V-3 | store 断言完整 | **通过** | 动作 2 表格 5 行 → `PET-18 动作 2-1 … 2-5` 五个 describe 块共 50 例，全绿；用例名逐行对应表行 |
| V-4 | 词表一致性有效 | **通过（含反向证明）** | 删 `'谢谢'` → `happy · 后端 22 词 / 前端 21 词` 红并报出 `expected [ '谢谢' ] to deeply equal []`，EXIT=1；改回后 `git diff --stat -- frontend/src/` 空 |
| V-5 | 解析器不静默放水 | **通过** | `--reporter=verbose` 显示 5 档各自条数 24/25/15/17/22（两侧相同）；把 Python 侧词表名改坏 → 4 例红并打印「没找到预期形状 …」，**不是跳过**；另有首次落地时两处形状假设错误造成的真实红（见 §6） |
| V-6 | stage 2 有明确结论 | **通过（做成功了，未放弃）** | `tests/safe-zone.spec.ts (16 tests)` 全绿，happy-dom 起得来，且不需要编译任何 `.vue` |
| V-7 | 未破坏既有门禁 | **通过** | `type-check` EXIT=0、`npm run build` EXIT=0（`✓ built in 7.27s`）、`git diff --stat -- ai-python/` 空（本卡不触发 Python 改动，故不跑全量 pytest，理由见 §7.3） |
| V-8 | 工作区自查 | **通过** | 相对空快照，`git status --short` 只多出 `frontend/package.json` / `package-lock.json` / `vitest.config.ts` / `tests/` |

**没有停手条件触发**（§5 四条逐条对照见 §9）。

## 2. 环境与开工快照

### 2.1 开工第一步

```
$ git -C C:/Users/Lenovo/Desktop/Verbot status --short | tee .run/wave4-E.txt
（无输出 = 工作区干净；文件已落盘 .run/wave4-E.txt，内容为空）

$ git -C C:/Users/Lenovo/Desktop/Verbot log --oneline -3
c393d10 docs(pet): G-5 真壳联合验收报告（J-1~J-12）+ 索引份数勘正 24→26
5f4e409 feat(pet14): 闲聊回复接通浮窗情绪演出（pet_dispatch 的第一个真实生产者）
1dc99ec docs(pet18): 立前端测试底座卡（vitest@3.2.4 钉 Vite5 + 情绪词表前后端一致性）
```

§0.8 硬前置满足：可见 `5f4e409 feat(pet14)`，且 `frontend/src/` 无未提交改动 ⇒ V-4/V-5 的「改坏再改回」有 git 安全网。

### 2.2 工具链现采

```
$ node -v
v26.13.0
$ npm view happy-dom version        # 用 D:/Nodejs/npm.cmd
21.0.4
```

npm 可执行文件走 `/d/Nodejs/npm.cmd`（Git Bash），所有命令的 cwd 固定在 `C:/Users/Lenovo/Desktop/Verbot/frontend`。

### 2.3 `npm ls vite vitest` 起始 vs 终态

起始（未装 vitest）：

```
$ npm ls vite
verbot-frontend@0.1.0 C:\Users\Lenovo\Desktop\Verbot\frontend
├─┬ @vitejs/plugin-vue@5.2.4
│ └── vite@5.4.21 deduped
├─┬ unplugin-auto-import@21.1.0
│ └─┬ unplugin@3.4.0
│   └── vite@5.4.21 deduped
└── vite@5.4.21

$ npm ls vitest
verbot-frontend@0.1.0 C:\Users\Lenovo\Desktop\Verbot\frontend
└── (empty)
EXIT=1
```

终态（装完 vitest@3.2.4 + happy-dom@21.0.4）：

```
$ npm ls vite vitest
verbot-frontend@0.1.0 C:\Users\Lenovo\Desktop\Verbot\frontend
├─┬ @vitejs/plugin-vue@5.2.4
│ └── vite@5.4.21 deduped
├─┬ unplugin-auto-import@21.1.0
│ └─┬ unplugin@3.4.0
│   └── vite@5.4.21 deduped
├── vite@5.4.21
└─┬ vitest@3.2.4
  ├─┬ @vitest/mocker@3.2.4
  │ └── vite@5.4.21 deduped
  ├─┬ vite-node@3.2.4
  │ └── vite@5.4.21 deduped
  └── vite@5.4.21 deduped
EXIT=0
```

⇒ **vite 版本与份数一字未变**（5.4.21，唯一实体在根，其余 `deduped`）。`vitest@5.1.0` 会把 vite 顶到 `^6.4.0 || ^7.0.0`（卡 §0.2 现采），本卡按卡钉 `^3.2.4` 避开。`happy-dom` 与 vitest 的 peer 关系已 deduped，没有第二份：

```
$ npm ls happy-dom
verbot-frontend@0.1.0 C:\Users\Lenovo\Desktop\Verbot\frontend
├── happy-dom@21.0.4
└─┬ vitest@3.2.4
  └── happy-dom@21.0.4 deduped
```

## 3. 动作 1 · 底座交付

### 3.1 安装（原始输出）

```
$ npm install -D vitest@^3.2.4
added 34 packages, and audited 170 packages in 44s
...
npm warn install-scripts 2 packages have install scripts not yet covered by allowScripts:
npm warn install-scripts   esbuild@0.21.5 (postinstall: node install.js)
npm warn install-scripts   vue-demi@0.14.10 (postinstall: node -e "try{require('./scripts/postinstall.js')}catch(e){}")
EXIT=0

$ npm install -D happy-dom
added 6 packages, and audited 176 packages in 11s
EXIT=0
```

`install-scripts` 那两行是本机 npm 的 allow-scripts 策略提示，不是失败：`esbuild` 与 `vue-demi` 早已随 vite/pinia 存在，且随后 `npm run build` EXIT=0 证明二进制可用（未 approve 任何脚本，也未改任何 npm 配置）。

### 3.2 `frontend/package.json` 的改动（唯一 2 处 +2 行）

```diff
     "preview": "vite preview",
-    "type-check": "vue-tsc --noEmit"
+    "type-check": "vue-tsc --noEmit",
+    "test": "vitest",
+    "test:run": "vitest run"
   },
@@ devDependencies @@
+    "happy-dom": "^21.0.4",
+    "vitest": "^3.2.4",
```

`git diff --stat` 实测 `frontend/package.json | 6 +-`（3 行改 + 3 行新），既有依赖版本一字未动。

### 3.3 `frontend/vitest.config.ts`（新建 33 行）

关键内容：`test: { environment: 'node', include: ['tests/**/*.spec.ts'] }` + 手写 `resolve.alias` 的 `'@' → ./src`。

两条实现决定（都按卡 §3 动作 1 / §0.4 的明文要求）：

1. **不 import `vite.config.ts`**：那份配置带 `server.port 5175 + strictPort + /api、/ws 代理`，还挂 `AutoImport`/`Components` 两个会读写 `src/auto-imports.d.ts`、`src/components.d.ts` 的插件。测试进程里加载它们只有风险没有收益。副作用：**vitest.config.ts 优先于 vite.config.ts 被 Vitest 读取**，因此本套测试里 `@vitejs/plugin-vue` 不存在，**import 任何 `.vue` 都会红** —— 这正是卡 §3 动作 5「不测 `.vue` 组件渲染」的机械保证，写进了配置头注释。
2. **不配 `globals: true`、不往 tsconfig `types` 塞 `vitest/globals`**：三个用例文件都显式 `import { describe, it, expect } from 'vitest'`，因此 `vue-tsc` 的门禁面完全不受影响（V-1/V-7 EXIT=0）。
3. 落地时踩到一个**注释级**坑（记在这里省后来者时间）：头注释里写 `` `tests/**/*.spec.ts` `` 会让 `*/` 提前闭合块注释，esbuild 直接报 `Unexpected "*"` 并导致 `failed to load config`。改成中文表述后通过。

```
X [ERROR] Unexpected "*"
    vitest.config.ts:9:33:
      9 │  *   2. include 只收 `tests/**/*.spec.ts`，测试文件一律放...
        ╵                              ^
failed to load config from C:\Users\Lenovo\Desktop\Verbot\frontend\vitest.config.ts
```

## 4. 动作 2 + 3 · stage 1 交付（V-2 / V-3）

### 4.1 V-2：`npm run test:run` 原始输出

```
> verbot-frontend@0.1.0 test:run
> vitest run

 RUN  v3.2.4 C:/Users/Lenovo/Desktop/Verbot/frontend

 ✓ tests/emotion-wordlist-parity.spec.ts (15 tests) 7ms
 ✓ tests/pet-emotion-store.spec.ts (50 tests) 10ms
 ✓ tests/safe-zone.spec.ts (16 tests) 18ms

 Test Files  3 passed (3)
      Tests  81 passed (81)
   Start at  23:55:06
 Duration  869ms (transform 122ms, setup 0ms, collect 217ms, tests 35ms, environment 358ms, prepare 388ms)

EXIT=0
```

### 4.2 V-3：动作 2 表格逐行 → 用例名对照

| 卡 §3 动作 2 的断言行 | 本卡用例（`describe` 名） | 例数 | 结果 |
|---|---|---|---|
| `EMOTION_LABELS` 恰好 6 项且顺序无关等于白名单 | `PET-18 动作 2-1 · EMOTION_LABELS 白名单不可扩`（恰好 6 项 / 顺序无关 / 无重复项） | 3 | 全绿 |
| `EMOTION_PET_STATE` 每档 → `emo_<tag>`，6 值互不相同 | `PET-18 动作 2-2 · EMOTION_PET_STATE 六档互不相同`（映射式 / 互不相同 / 定义域覆盖 / 情绪态可打断） | 4 | 全绿 |
| `to_emotion('joy'/''/null/123/'HAPPY')` → neutral；`'sad'` → sad | `PET-18 动作 2-3 · to_emotion 非法取值回落 neutral 且不抛异常`（9 条非法 + 6 条原样） | 15 | 全绿 |
| `is_interruptible` 忙态 false / idle·emo_happy·success true | `PET-18 动作 2-4 · is_interruptible 优先级 speaking > listening > thinking > 情绪 > idle`（4 忙 + 3 可打断 + hide 专条） | 8 | 全绿 |
| `classify_emotion_local`：6 档各 ≥2 样本 + 空串/纯空格/无关键词 → neutral | `PET-18 动作 2-5 · classify_emotion_local 六档可用且回落安全`（13 条样本 + 每档 ≥2 的自检 + 3 条空白 + 3 条链序） | 20 | 全绿 |

非法取值比卡要求的 5 条多做到 9 条（补 `'neutral '`、`{}`、`[]`、`'emo_happy'`——最后一条钉「状态名 ≠ 情绪标签」，防止有人把 `emo_happy` 直接喂回 `to_emotion` 还以为拿到了 happy）。

`动作 2-5` 里那条 **「每档至少 2 条样本」** 是对用例自身的约束（防后来者删样本把这条测试掏空），不是对被测代码的断言。

## 5. V-4 · 词表一致性正向 + 反向证明

### 5.1 正向：parity 用例原始输出（`--reporter=verbose`，节选该文件）

```
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-0 · 解析器总闸（失败必须报错，不许静默跳过） > 25 处解析目标全部成功（词表 5×2 + 辅助点 15；当前失败 0 处） 1ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-0 · 解析器总闸（失败必须报错，不许静默跳过） > 源文件可读且非空 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-1 · 五组词表逐档集合相等 > worried · 后端 24 词 / 前端 24 词：差集双向为空 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-1 · 五组词表逐档集合相等 > sad · 后端 25 词 / 前端 25 词：差集双向为空 1ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-1 · 五组词表逐档集合相等 > shy · 后端 15 词 / 前端 15 词：差集双向为空 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-1 · 五组词表逐档集合相等 > excited · 后端 17 词 / 前端 17 词：差集双向为空 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-1 · 五组词表逐档集合相等 > happy · 后端 22 词 / 前端 22 词：差集双向为空 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-1 · 五组词表逐档集合相等 > 五档总词数 = 103（两侧同时删词也拦得住） 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-2 · 标签白名单与优先级链 > EMOTION_LABELS 两侧集合相等（后端 6 值 = 前端 6 值） 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-2 · 标签白名单与优先级链 > 优先级链 worried > sad > shy > excited > happy 两侧顺序相同 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-2 · 标签白名单与优先级链 > 缺省回落标签一致（后端 DEFAULT_EMOTION = 前端两处回落字面量） 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-3 · 阈值 / 字符集 / 叠词正则 > EXCLAMATION_THRESHOLD 两侧数值相等 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-3 · 阈值 / 字符集 / 叠词正则 > 感叹号字符集两侧相等（后端 _EXCLAMATION_CHARS vs 前端 ch === 判定） 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-3 · 阈值 / 字符集 / 叠词正则 > 前端叠词正则 = 后端由 REDUPLICATION_THRESHOLD 推出的正则体 0ms
 ✓ tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-3 · 阈值 / 字符集 / 叠词正则 > 叠词排除字符集两侧相等（后端 _NON_REDUPPLICATING vs 前端 NON_REDUPLICATING） 0ms
```

15 例覆盖 5 组词表 + `EMOTION_LABELS` + 优先级链 + `DEFAULT_EMOTION` + `EXCLAMATION_THRESHOLD` + 感叹号字符集 + `REDUPLICATION_THRESHOLD`→叠词正则 + 叠词排除字符集。这比 PET-14 报告 §4.2 的一次性脚本 `.run/pet14-charset-check.py` 多做到的事：**它现在是回归断言，而不是跑一次就完的核对**（该报告 §4.2「本报告该条建议已被吸收，措辞核对一致」一句我已逐字核对，与本卡交付一致）。

### 5.2 反向证明：临时删掉 `'谢谢'`

临时 diff 原文（`git diff -- frontend/src/stores/pet.ts`，只 1 行）：

```
warning: in the working copy of 'frontend/src/stores/pet.ts', LF will be replaced by CRLF the next time Git touches it
diff --git a/frontend/src/stores/pet.ts b/frontend/src/stores/pet.ts
index 5a2507e..f6ae470 100644
--- a/frontend/src/stores/pet.ts
+++ b/frontend/src/stores/pet.ts
@@ -74,7 +74,7 @@ const WORRIED_WORDS = ['怎么办', '咋办', '出错了', '出问题了', '报
 const SAD_WORDS = ['难过', '伤心', '失落', '郁闷', '沮丧', '失望', '难受', '无聊', '没意思', '唉', '好累', '累了', '对不起', '抱歉', '遗憾', '可惜', '再见', '拜拜', '下次聊', '先走了', '哭了', '想哭', '惨', 'sad', 'upset']
 const SHY_WORDS = ['害羞', '不好意思', '羞涩', '过奖', '哪里哪里', '夸张了', '低调', '偷偷', '捂脸', '别夸', '唔', '呃', 'emm', '嗯哼', 'shy']
 const EXCITED_WORDS = ['哇', '天哪', '我的天', '我去', '竟然', '居然', '太棒了', '太开心', '激动', '惊喜', '绝了', '冲呀', '冲啊', '万岁', 'yay', 'wow', 'amazing']
-const HAPPY_WORDS = ['谢谢', '感谢', '多谢', '辛苦了', '真棒', '好棒', '不错', '厉害', '赞', '优秀', '喜欢', '开心', '高兴', '满意', '太好了', '好耶', '完美', '靠谱', '给力', 'thanks', 'great', 'nice']
+const HAPPY_WORDS = ['感谢', '多谢', '辛苦了', '真棒', '好棒', '不错', '厉害', '赞', '优秀', '喜欢', '开心', '高兴', '满意', '太好了', '好耶', '完美', '靠谱', '给力', 'thanks', 'great', 'nice']
```

（那行 `LF will be replaced by CRLF` 是编辑器写回时的行尾提示，git 归一化后 diff 只有 1 行；改回后 `git diff` 为空，见 §5.3。）

改坏后的 `npm run test:run` 原始输出（红出来的 3 条断言消息）：

```
⎯⎯⎯⎯⎯⎯⎯ Failed Tests 3 ⎯⎯⎯⎯⎯⎯⎯

 FAIL  tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-1 · 五组词表逐档集合相等 > happy · 后端 22 词 / 前端 21 词：差集双向为空
AssertionError: 只在后端 _HAPPY 有、前端 HAPPY_WORDS 漏掉的词: expected [ '谢谢' ] to deeply equal []

- Expected
+ Received

- []
+ [
+   "谢谢",
+ ]

 ❯ tests/emotion-wordlist-parity.spec.ts:409:9

 FAIL  tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-1 · 五组词表逐档集合相等 > 五档总词数 = 103（两侧同时删词也拦得住）
AssertionError: 前端五档总词数: expected 102 to be 103 // Object.is equality

- Expected
+ Received

- 103
+ 102

 ❯ tests/emotion-wordlist-parity.spec.ts:424:32

 FAIL  tests/pet-emotion-store.spec.ts > PET-18 动作 2-5 · classify_emotion_local 六档可用且回落安全 > 「谢谢」→ happy
AssertionError: expected 'neutral' to be 'happy' // Object.is equality

Expected: "happy"
Received: "neutral"

 ❯ tests/pet-emotion-store.spec.ts:129:42

 Test Files  2 failed (2)
      Tests  3 failed | 62 passed (65)
   Start at  23:52:24
   Duration  574ms (transform 90ms, setup 0ms, collect 175ms, tests 27ms, environment 0ms, prepare 257ms)

EXIT=1
```

三处红分别证明三件事，互相独立：

1. **差集断言有效**：`onlyIn(后端, 前端)` 精确报出缺失的那个词 `'谢谢'`，用例名同时把条数从 22/22 改成了 22/**21** —— 不是只报「不等」。
2. **总词数断言有效**：它是「两侧同时删词」的兜底闸（差集双向都为空时仍会红），现采证实删一边会同时触发两条。
3. **store 用例与词表用例耦合方向正确**：同一次改动让 `classify_emotion_local('谢谢')` 从 happy 落回 neutral，说明兜底演出真的会被词表漂移改变，漂移不是纸面风险。

### 5.3 立即改回后的零 diff 证明

```
$ git diff --stat -- frontend/src/
warning: in the working copy of 'frontend/src/stores/pet.ts', LF will be replaced by CRLF the next time Git touches it
（无 stat 输出 = 零 diff）

$ git diff --stat -- frontend/src/ ai-python/ desktop/ contracts/ 2>&1 | grep -v '^warning:'
（以上为全部输出）
```

## 6. V-5 · 解析器不会静默放水

要求是「解析不出 5×2 组就报错，不许静默跳过」。三条独立证据：

**证据 1（正向可核对条数）**：`--reporter=verbose` 的输出里，5 档各自用例名都带**当次解析出来的条数**（`worried · 后端 24 词 / 前端 24 词` …，见 §5.1），不是写死的字符串——用例名由 `countOf(WORD_GROUPS[i])` 在收集期生成。此外总闸用例名 `25 处解析目标全部成功（词表 5×2 + 辅助点 15；当前失败 0 处）` 中的 `25` 由 `WORD_GROUPS.length * 2 + AUX_CHECKS.length` 自动算出，后来者加了解析点忘了并进总闸时，这个数字会自己变。

**证据 2（改坏 Python 侧词表名 → 报错而不是跳过）**：把 `GROUPS` 里 happy 档的后端标识符 `_HAPPY` 临时改成 `_HAPPY_XXX`（**改在测试侧的查找名，未动 `ai-python/` 源码**，原因与等价性见 §8.2）后：

```
 Test Files  1 failed | 1 passed (2)
      Tests  4 failed | 61 passed (65)
   Start at  23:53:16
   Duration  560ms
EXIT=1

 FAIL  tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-1 · 五组词表逐档集合相等 > happy · 后端 解析失败 词 / 前端 22 词：差集双向为空
AssertionError: 解析失败：C:\Users\Lenovo\Desktop\Verbot\ai-python\app\core\emotion.py 里的 _HAPPY_XXX：没找到预期形状 `_HAPPY_XXX: Final[tuple[str, ...]] = (`
  （书写形状变了 = 需要同步改本测试，见 PET-18 卡 §3 动作 3「风险与边界」）: expected false to be true

 FAIL  tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-1 · 五组词表逐档集合相等 > 五档总词数 = 103（两侧同时删词也拦得住）
AssertionError: 先让解析器成功: expected [ Array(1) ] to deeply equal []
+ [
+   "[后端词表 happy] 解析失败：C:\\Users\\Lenovo\\Desktop\\Verbot\\ai-python\\app\\core\\emotion.py 里的 _HAPPY_XXX：没找到预期形状 `_HAPPY_XXX: Final[tuple[str, ...]] = (`
+   （书写形状变了 = 需要同步改本测试，见 PET-18 卡 §3 动作 3「风险与边界」）",
+ ]

 FAIL  tests/emotion-wordlist-parity.spec.ts > PET-18 动作 3-2 · 标签白名单与优先级链 > 优先级链 worried > sad > shy > excited > happy 两侧顺序相同
AssertionError: 前端分支顺序 vs 后端: expected [ 'worried', 'sad', 'shy', …(2) ] to deeply equal [ 'worried', 'sad', 'shy', …(2) ]
  [
    "worried",
    "sad",
    "shy",
    "excited",
-   "_HAPPY",
+   "happy",
  ]
```

关键三点：**EXIT=1**（不是 0）、失败条数是 4 而不是 0（总闸 + 该档 + 总词数 + 优先级链，一处形状坏会连锁报警）、用例名里直接出现 `后端 解析失败 词`。改回后 `Tests 65 passed (65)`，且 `git diff --stat -- ai-python/` 全程为空。

**证据 3（真实事故，不是我设计的实验）**：本卡第一次落地时，两处形状假设写错了——Python 的 f-string 构造式实际是 `(.)\1{{{REDUPLICATION_THRESHOLD - 1},}}`（三个左花括号，我按两个写的），前端 `const REDUPLICATION_RE = /(.)\1{2,}/` 本仓风格**不带行尾分号**（我按 `;` 收尾写的）。结果不是跳过，而是 3 条红 + `EXIT=1`：

```
 FAIL  ... > 25 处解析目标全部成功（… 当前失败 2 处）
+ [
+   "[叠词正则构造式 后端] 解析失败：… 里没找到叠词正则的构造式 (.)\1{{{REDUPLICATION_THRESHOLD - 1},}}，说明后端改成了别的写法",
+   "[叠词正则字面量 前端] 解析失败：… 里没找到预期形状 const REDUPLICATION_RE = /…/;",
+ ]
 Test Files  1 failed | 1 passed (2)
      Tests  3 failed | 62 passed (65)
EXIT=1
```

⇒ 解析失败一定报警，不会悄悄退化成「少测一档」。修完两条正则后才是 §4.1 的 81 全绿。叠词那条现在还会额外拒绝正则带标志位（`if (m[2] !== '') fail(...)`），因为后端 `re.compile` 没有 flags。

## 7. V-6 / V-7 · stage 2 结论与门禁复验

### 7.1 V-6：stage 2 **做成功了，没有放弃**

`tests/safe-zone.spec.ts` 用 `// @vitest-environment happy-dom` 起 DOM，16 例全绿：

```
$ npm run test:run -- tests/safe-zone.spec.ts

 RUN  v3.2.4 C:/Users/Lenovo/Desktop/Verbot/frontend

 ✓ tests/safe-zone.spec.ts (16 tests) 15ms

 Test Files  1 passed (1)
      Tests  16 passed (16)
   Start at  23:54:11
   Duration  773ms (transform 40ms, setup 0ms, collect 37ms, tests 15ms, environment 302ms, prepare 109ms)

EXIT=0
```

卡 §3 动作 4 要求的三件事，逐件对应（用例分组名即卡里的 ①②③）：

| 卡要求 | 本卡实现 | 结论 |
|---|---|---|
| ① 空命中区 → 空数组 | `动作 4-①` 3 例：`600×400 极小视口 + 空 DOM → []`；`1280×800 空 DOM → 只剩 [{1040,0,240,48}]`；`innerWidth=0 → []` | 做了，但**卡的原命题需要修正**：`collectForbidden()` 在非极小视口下永远会追加右上角常量矩形（`TITLEBAR_SLOT = 240×48`，不查 DOM），所以「空命中区 = 空数组」只在 tiny 分支或 `innerWidth<=0` 时成立。我按真实行为钉了三种情形而不是把断言写成假的 |
| ② 两个重叠矩形 → 交集只出一份、按边严格判定（引用 hit.rs 用例名） | `动作 4-②` 3 例：重叠 dialog → **各出一份**、顺序 = DOM 顺序；贴右边缘 `right == innerWidth` → clamp 后保留；整体移出右侧 `left >= innerWidth` → clamp 后 w=0 丢弃 | **卡的原命题与实现不符，按实际行为钉**：`collectForbidden()` 不做合并、不做去重、不做相交——一命中一矩形。真正的「交集只出一份 + 严格边」在 Rust（`hit.rs::intersect_is_strict_on_edges`），前端重复实现一份相交逻辑既违反「避让全在 Rust」的设计，也等于测自己的测试代码。详见 §8.8 |
| ③ 不可见/零尺寸矩形被丢弃（`SpeechBubble.vue` 的 `rect()` 口径） | `动作 4-③` 4 例：0×0 元素丢弃；未打桩（happy-dom 恒返回全 0）元素丢弃；抽屉 `left:-260,right:0` 移出左边界丢弃；`h=0` 有宽无高丢弃 | 做了 |
| （卡未要求，但顺手能钉的）| `动作 4-④` 6 例：Composer 上沿外扩 24px、超界 clamp、采集顺序固定为 composer→dialog→sidebar→titlebar→subtitle、极小视口只留前两组、侧栏 `.side.is-open` 优先于 `.side`、`SELECTORS` 表与设计 §7.1 逐字对齐 | 做了 |

不确定源已经消掉：`useSafeZone.ts` 只有 `import type { Rect } from '@/components/pet/types'`，是**类型-only 导入**，被 esbuild 直接擦除；`types.ts` 是纯 `.ts`。所以插件链（auto-import / components）根本不参与，**不需要编译任何 `.vue`**，卡 §0.5 与 §5 里最担心的那条路没有触发。

### 7.2 V-7：既有门禁

```
$ npm run type-check
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit

TYPECHECK_EXIT=0

$ npm run build
> verbot-frontend@0.1.0 build
> vue-tsc --noEmit && vite build
...（逐 chunk 列表略，尾部两条如下）
dist/assets/el-table-column-fgZqYCZC.js         90.04 kB │ gzip:  30.89 kB
dist/assets/index-CpqliQvR.js                  372.45 kB │ gzip: 137.63 kB
✓ built in 7.27s
BUILD_EXIT=0
```

两个门禁都能跑，故都跑了（卡 §3 动作 1 明示「装完必须跑 `npm ls vite vitest` 与 `npm run build`」）。`npm run build` 会重写 `frontend/dist/`，该目录由 `.gitignore:49  dist/` 忽略，不进 git 状态（收尾 `git status --short` 可证，见 §10）。

### 7.3 V-7：Python 全量测试

```
$ git diff --stat -- ai-python/
（无输出）
```

本卡**没有**任何 Python 侧改动，也没有任何 Python 侧新增测试（卡 §3 动作 5 明示「不给 Python 侧加测试，PET-14 已有 `test_emotion.py` 49 例」）。全量 pytest 的基线一致性由 PET-14 报告 §V-9 与主控 G-5 的复验负责；在零 diff 的前提下重跑 985 例只会重复消耗并撞上已知 flake（`test_wake.py`，任务明确要求不碰）。故此处按任务指示交付「`git diff --stat -- ai-python/` 空」这一条证据。

## 8. 未闭合项清单（诚实：真做了 / 绕过了 / 口径弱的）

1. **`tests/**` 不在 `vue-tsc` 的门禁面里（卡 §0.4 要求明确写出的那条）**
   现采 `tsconfig.json:25` 的 `include` 是 `["src/**/*.ts", "src/**/*.d.ts", "src/**/*.vue", "vite.config.ts"]`，**不含 `tests/`**。测试文件放在 `frontend/tests/` 下 ⇒ `npm run type-check` 根本不读它们，测试代码里的类型错误不会红门禁，只会在 vitest 运行时以行为偏差的形式暴露。
   选择理由：把测试塞进 `src/` 就要给 tsconfig 的 `types` 加 `vitest/globals`（卡 §0.4 禁用）或扩大 `include`（卡 §5 的停手条件）。**两条都没走**，代价是测试自身没有类型门禁。
   后续形态（另立卡）：新增 `tsconfig.test.json` + 一条独立 `type-check:tests` 脚本，既不碰主门禁也把测试纳入检查。

2. **V-5 的「改坏 Python 侧词表名」改的是测试侧的查找名，没动 `ai-python/` 源码**
   原因：Python :8000 由主控持有，若该服务带 `--reload`，对 `emotion.py` 的任何写入都可能触发 worker 重启，而任务把「重启或 kill 任何服务」列为禁止项。
   等价性说明：两条路径命中**完全相同**的代码——`markerAt()` 找不到形状 → 抛 `ParseError` → `attempt()` 收敛成 `{ok:false,error}` → 总闸 + 该档用例红 + EXIT=1。改源码里的 `_HAPPY` 和改测试里的查找名 `_HAPPY_XXX`，被破坏的都是「`emotion.py` 中存在 `_HAPPY: Final[tuple[str, ...]] = (` 这一形状」。
   口径弱在哪：没有演示「`emotion.py` 真的被改坏时读到的字节流确实变了」。这一半由 V-4 补上了——那次的 mutation 是**真·源文件** `frontend/src/stores/pet.ts`，并且 parity 立刻报出 `'谢谢'` 缺失，证明源文件读取是活的、每次运行都重读。

3. **一致性是「静态字面量比对」，不是「双端同输入对照」**
   本卡能保证：五组词表内容、`EMOTION_LABELS`、优先级链顺序、`DEFAULT_EMOTION`、`EXCLAMATION_THRESHOLD`、感叹号字符集、叠词正则体、叠词排除字符集这 8 类**字面量/形状**一致。
   本卡不能保证：给定同一条文本，`classify_emotion()`（Python）与 `classify_emotion_local()`（TS）返回同一个标签。若有人把前端的 `bangs >= EXCLAMATION_THRESHOLD` 判断挪到 happy 之后，或把 `>=` 改成 `>`，本卡的阈值断言仍然绿（形状没变，只是语义变了）。`动作 3-2` 的优先级链只比 `hit()/any()` 的**出现顺序**，不比比较运算符与 `||` 的短路次序。
   后续形态：把两侧共同吃进的一份 fixture（`文本 → 期望标签`）抽成 JSON，pytest 与 vitest 各跑一遍同一条表。这需要新增资产文件与 Python 用例，超出本卡白名单。

4. **大小写算法不等价（已在文件头写成显式 TODO）**
   后端 `text.lower()`、前端 `text.toLowerCase()`。当前 12 个英文关键词全是 ASCII，两侧行为相同；但 `İ`、`ẞ` 之类的 Unicode 折叠两者不一致。文件头 TODO 已写明「词表扩出非 ASCII 拉丁词时需要改成双端对照」。**没有假装测过**。

5. **`EXPECTED_TOTAL_WORDS = 103` 与 `排除集字符数 = 38` 是故意的 hair trigger**
   这两个魔法数字会让「两侧同时加词」这种**语义上正确**的改动也变红。这是设计意图不是缺陷：词表一旦漂移，兜底分类会在「后端没带 emotion」这条少见的分支上静默改变演出结果（PET-14 报告 §4.2 原话），所以宁可要求改动者显式确认一次数字。红的时候报错文案会直接指名是哪个常量该改。若主控认为这层摩擦不可接受，删掉 `动作 3-1` 的最后一条 `it` 即可，其余断言不受影响。

6. **本测试依赖两侧源码的书写形状（卡 §3 动作 3 明示要写清的一条）**
   会红的合法改动：词表改成从 JSON 读、`Final[tuple[str, ...]]` 换成 `Literal`/`Enum`/`dict`、TS 侧 `const X_WORDS = [...]` 换成函数返回值或 `as const` 对象、`REDUPLICATION_RE` 加上 `i` 标志位、给 `DEFAULT_EMOTION` 换成别的写法。
   红的时候长什么样：见 §6 证据 2 与证据 3 的原文——`没找到预期形状 \`_HAPPY_XXX: Final[tuple[str, ...]] = (\``（错误消息自带「书写形状变了 = 需要同步改本测试」一句）。
   口径：这是**提醒同步改测试**的机制，不是 flaky 指标。请勿因为「它红了」就删掉；正确处置是同步改 `tests/emotion-wordlist-parity.spec.ts` 的解析器。

7. **stage 1 没有覆盖 `dispatch_emotion()` 的丢弃路径**
   卡 §3 动作 2 只要求测「已导出的东西」，而 `dispatch_emotion` 挂在 store 实例上：要测它得 `createPinia()` + `setActivePinia()` + 往 `window.__TAURI__` 塞替身（`pet.ts:128` 读的就是这个），并会连带触发 `dispatch()` 的记账副作用。这已越过「纯函数」边界，属卡 §5 的「不重构就测不了」那一类，我没有为此改被测代码，也没有塞 window 替身。
   现状：忙态丢弃、`emotion_source` 记账、`last_emotion_dropped_at` 仍然只有**静态阅读级证据**（PET-14 报告 §3）。后续形态：等 store 的 Tauri 依赖收敛成单一入口后，用 `vi.stubGlobal('__TAURI__', ...)` 做替身级测试；不需要重构，但需要一次专门设计「哪些字段算派发成功」的判据。

8. **stage 2 的「重叠矩形交集只出一份」与本卡实际钉的行为不同（卡的判据要修正）**
   卡 §3 动作 4 ② 写的是「构造两个重叠矩形 → 交集只出一份且按边严格判定（与 hit.rs 的 4 个 Rust 测试同一口径）」。现采 `useSafeZone.ts:105-112`（`collect_dialogs` 把每个 `[role="dialog"]` 都 push 进 out）与 `:126-149`（`collectForbidden` 只做顺序拼装，无任何相交/去重）⇒ **前端不存在「交集只出一份」这件事**。
   我按实现钉的是：一命中一矩形、顺序即 DOM 顺序、贴边保留、离屏 clamp 成退化后丢弃，并在用例注释与断言消息里引用了 `empty_regions_is_full_passthrough` / `hit_and_miss` / `intersect_is_strict_on_edges` / `forbidden_scale_conversion` 四个 Rust 用例名，说明严格边判定的归属层在 Rust。
   若主控认为「前端也该去重」是设计意图，那是**功能改动**，不在本卡范围（卡 §2 禁止改被测源码），需另立卡。

9. **stage 2 的矩形是打桩出来的，happy-dom 不做布局**
   `measure()` 依赖 `getBoundingClientRect`，happy-dom 对该方法**恒返回全 0**（无布局引擎）。因此每个「看得见」的元素都要 `setBox()` 手工喂矩形，「不可见」则是「不打桩」——两者恰好走同一退化分支（全 0 ⇒ w<=0 ⇒ 丢弃），与真实浏览器 `display:none` 的结果一致，但这个「一致」是**推理得到的，不是 happy-dom 实测出来的**。同理 `transform: translateX(-100%)` 到底会不会把 `.side` 的量测结果移出视口，happy-dom 不建模；我用 `left:-260, right:0` 直接构造出那个几何结果来代表它。
   所以本组用例钉的是 `measure()/clamp()/丢弃` 这套**算法**，不是「真实浏览器量得出这个数」。后者属真壳范围，已由 G-5（`doc/电子规划/p4/report/PET-Wave4-G5-真壳验收.md`）覆盖。

10. **没有 CI 入口**：本仓无前端 CI 门禁（卡 §3 动作 5 明示不配）。`npm run test:run` 目前只能由人或主控触发。测试装了但没有执行器，是最容易退化成「再也没人跑」的一条。建议在主控的提交钩子里加一条最小 `vitest run`（本卡无权配置）。

11. **`frontend/dist/` 被 `npm run build` 重写**：属卡 §3 动作 1 明确要求的动作，产物目录被 `.gitignore:49` 忽略，不进 git 状态。列在这里只为可追溯。

12. **本机 npm 的 `allow-scripts` 提示**（§3.1 原文）：`esbuild@0.21.5` / `vue-demi@0.14.10` 的 postinstall 未被 approve。这是既有环境状态（两者早已存在），不是本卡引入的改动；`npm run build` EXIT=0 已证明不受影响。后来者若在别的机器上装依赖，看到这条 warn 不代表装坏了。

## 9. 停手条件对照（卡 §5，四条全部未触发）

| 停手条件 | 是否触发 | 现采依据 |
|---|---|---|
| `npm install` 失败 / vite 被顶到 6+ 且 `overrides` 也解决不了 | **未触发** | 两次 install 均 EXIT=0；`npm ls vite vitest` 终态 vite 仍 `5.4.21` 且单份 |
| 发现「不重构就根本没法测」的目标 | **未触发** | stage 1 全部用既有导出跑通；stage 2 的 `useSafeZone` 是 `export function` + 具名返回，直接可测。§8.7 那条（`dispatch_emotion`）我按「卡 §3 动作 2 的范围本来就不含它」处理，没有重构、也没有顺手加导出 |
| 词表两侧结构差异大到无法机械比对 | **未触发** | 两侧都是「具名常量 + 字符串字面量集合」，迷你解析器 25 个目标全部命中，8 类比对全部可静态判定（只有 §8.3/§8.4 两条属语义等价而非字面等价，已如实登记） |
| 任何需要改 `tsconfig` 才能让 `vue-tsc` 通过的 | **未触发** | `tsconfig.json` 零 diff；`npm run type-check` EXIT=0；代价写在 §8.1 |

## 10. 收尾自查

交付全部写完后的最终 `git status --short`（原始输出）：

```
$ git status --short
 M frontend/package-lock.json
 M frontend/package.json
?? doc/电子规划/p4/report/PET-18-报告.md
?? frontend/tests/
?? frontend/vitest.config.ts
```

相对开工快照 `.run/wave4-E.txt`（**0 字节，开工时工作区完全干净**）多出的 5 项全在白名单内：`frontend/package.json`、`frontend/package-lock.json`、`frontend/vitest.config.ts`、`frontend/tests/`（3 个 spec）、本报告。

收尾再跑一遍全量（与 §4.1 同源，确认落笔过程中没碰坏任何东西）：

```
$ npm run test:run
 ✓ tests/emotion-wordlist-parity.spec.ts (15 tests) 5ms
 ✓ tests/pet-emotion-store.spec.ts (50 tests) 7ms
 ✓ tests/safe-zone.spec.ts (16 tests) 14ms

 Test Files  3 passed (3)
      Tests  81 passed (81)
   Start at  23:57:37
   Duration  870ms (transform 93ms, setup 0ms, collect 215ms, tests 26ms, environment 323ms, prepare 469ms)

TEST_EXIT=0
```

```
$ git diff --stat -- frontend/src/ ai-python/ desktop/ contracts/ 2>&1 | grep -v '^warning:'
（空 = 四个目录零 diff）

$ git diff --stat
 frontend/package-lock.json | 541 +++++++++++++++++++++++++++++++++++++++++++++
 frontend/package.json      |   6 +-
 2 files changed, 546 insertions(+), 1 deletion(-)
```

新增文件行数：

| 文件 | 行数 | 性质 |
|---|---|---|
| `frontend/vitest.config.ts` | 33 | 新建（底座配置） |
| `frontend/tests/pet-emotion-store.spec.ts` | 159 | 新建（动作 2，50 例） |
| `frontend/tests/emotion-wordlist-parity.spec.ts` | 498 | 新建（动作 3，15 例 + 解析器，含大量形状假设注释） |
| `frontend/tests/safe-zone.spec.ts` | 204 | 新建（动作 4，16 例） |
| `frontend/package.json` | +3 行（scripts 2 条 + devDeps 2 条，`6 +-`） | 修改 |
| `frontend/package-lock.json` | +541 行 | npm 自动产生 |

给主控的一句话：**stage 1 + stage 2 全绿（81 例 / 3 文件 / 869ms），vite 仍 5.4.21，四个源码目录零 diff，未提交任何东西，等主控落库。**

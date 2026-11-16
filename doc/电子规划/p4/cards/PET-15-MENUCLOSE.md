# PET-15 · 形象尺寸菜单补显式关闭入口（AG-PET-MENUCLOSE）

- 依据：`doc/电子规划/agent-system-audit-2026-11-11.md` §2 #22、§1.1（「第一次上手」路径未打磨）；`doc/电子规划/p4/report/PET-10-报告.md`（自述「真实 Esc / 点桌面关菜单不可达」）
- 仓库：`C:\Users\Lenovo\Desktop\Verbot`（branch `master`）
- 交付物：`doc/电子规划/p4/report/PET-15-报告.md`（新建）
- Wave 4 · Lane B。与 Lane A/C/D 白名单互斥，见 `PET-Wave4-派发说明.md` §4。

---

## 0. 前置事实（2026-11-16 实测）

1. 浮窗**不可获得键盘焦点**：`desktop/src-tauri/src/pet.rs:153` 建窗 `focusable(false)`，`:160` 运行时再降级 `set_focusable(false)`，Win32 兜底 `WS_EX_NOACTIVATE`。这是 PET-1 的**刻意设计**（不抢用户焦点，D41 条款），**不得为了菜单而改回来**。
2. 因此 `PetSizeMenu.vue:31-35` 的 `on_keydown` Esc 分支在真壳里**收不到键盘事件**——它在浏览器态能过（PET-10 报告就是这么过的），真壳不能。
3. `PetSizeMenu.vue:37-43` 的 `on_pointerdown` 只在**窗口内**有效；注释自己写明「点在桌面（窗口外）收不到事件，属真实限制」。
4. 现在唯一能关菜单的可达路径是**选中任一档位**（`choose()` → `emit('close')`，`:70-73`）。也就是说：右键打开菜单后改主意，只能靠「随便选一个档位」退出——这是可达性缺陷，不是样式问题。
5. 命中区不受影响：`rect()`（`:76-87`）返回根容器 `getBoundingClientRect()`，新增按钮在根内，自动被 `PetWindow.vue` 的 `collect_regions` 收进去，**无需改 PetWindow.vue**。

## 1. 可写路径（白名单）

- `frontend/src/components/pet/PetSizeMenu.vue`
- `doc/电子规划/p4/report/PET-15-报告.md`（新建）

## 2. 禁止

- 改 `desktop/src-tauri/**`（尤其**不许**为了让 Esc 生效而放开 `focusable`、不许加 IPC 命令、不许改 `capabilities/**`）
- 改 `frontend/src/views/PetWindow.vue`、`components/pet/types.ts`、`stores/pet.ts`（Lane A 独占）、`components/pet/PetStage.vue`
- 改 `LEVELS` 四档取值、`role="menu"` / `role="menuitemradio"` 语义、`:aria-checked` 绑定、`rect()` 的返回契约
- 引入 Teleport / 焦点陷阱 / `tabindex` 抢焦点（与「不抢焦点」前提冲突）
- 引入新依赖、新 CSS 变量、改设计令牌
- `git commit` / `push` / `stash` / `checkout`

## 3. 动作

1. 在菜单头部加**一个纯靠指针点击生效**的关闭按钮：`<button type="button" class="pet-size__close" role="menuitem" aria-label="关闭尺寸菜单" @click="emit('close')">✕</button>`，配 `.pet-size__close` 样式（与 `.pet-size__item` 同族：透明底、hover 用 `--accent` 14%、`cursor: pointer`）。
2. 关闭按钮必须在 `role="menu"` 容器内、且在 `LEVELS` 循环之外，**不得**参与 `aria-checked` 语义（它不是 radio）。
3. 保留 Esc 与窗口外点击两条既有路径不删（浏览器态仍可用），只在文件头注释里把「真壳可达性」写清楚：Esc 在真壳不可达（`focusable(false)`），显式关闭按钮是**唯一**不依赖焦点与档位的退出路径。
4. 点击关闭按钮**不得**触发 `on_pointerdown` 的二次 close（它在 `root` 内，`:41` 的 `contains` 判断已覆盖，确认即可，不要为此加特判）。

## 4. 验收（贴原始输出）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | `git diff --stat -- frontend/src/components/pet/` **只有 `PetSizeMenu.vue` 一个文件** | 原始输出 |
| V-2 | 零 Rust 改动 | `git diff --stat -- desktop/` 为空 |
| V-3 | 类型检查 | `cd frontend; npm run type-check` 0 error（门禁 G-1） |
| V-4 | 关闭按钮存在且只依赖指针 | `Select-String 'pet-size__close'` 命中 ≥2（模板 + 样式）；`aria-label="关闭尺寸菜单"` 命中 1 |
| V-5 | 契约未退化 | `LEVELS` 四档字面量 `0.3/0.5/1/1.5` 仍全命中；`role="menuitemradio"` 与 `:aria-checked` 各命中 1；`rect()` 函数体未改 |
| V-6 | 真壳可达性 | 浏览器态（CDP 或手动）打开菜单 → 点 ✕ → 菜单消失，贴原始事件/断言输出；**若本波未起真壳，此项写「待主控 G-5 复跑」，不得声称真壳通过** |

## 5. 上报主控（停手条件）

- 发现不加焦点就无法关闭菜单（例如 WebView2 在 `WS_EX_NOACTIVATE` 下连指针 `click` 都收不到）→ 停，贴现象，交主控裁决（这时才需要动 Rust，超出本卡前提）。
- 发现必须改 `PetWindow.vue` 才能让按钮命中 → 停（与 Lane A 冲突面）。

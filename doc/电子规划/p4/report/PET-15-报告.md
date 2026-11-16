# PET-15 报告 · 形象尺寸菜单显式关闭按钮（Wave 4 Lane B）

- 任务书：`doc/电子规划/p4/cards/PET-15-MENUCLOSE.md`
- 来由：`doc/电子规划/agent-system-audit-2026-11-11.md` §2 #22（`focusable(false)` ⇒ 真壳收不到 Esc，建议的显式关闭按钮未加）
- 交付：`frontend/src/components/pet/PetSizeMenu.vue`（+35/−1）+ 本报告
- 执行方式：泳道智能体实现，主控复核代码后**由主控撰写本报告**（Lane B 智能体未产报告；主控逐行读过 diff 并自己复跑全部 V，未达成的项按实标注）

## 一、结论

**代码达成，真壳未验。** 菜单现在有一条**只依赖指针点击**、不依赖键盘焦点、也不依赖「必须选中某个档位」的退出路径；Rust 零改动、契约零退化、类型检查 0 error。V-6 的真壳可达性**本卡未跑**（真壳由主控在 G-5 统一复跑），不声称真壳通过。

## 二、缺陷与修复

改动前的三条关闭路径在真壳里各有问题（这就是审计 #22 的实质）：

| 原路径 | 实现位置 | 真壳可达性 |
|---|---|---|
| Esc 关闭 | `on_keydown`，`window` capture keydown | **不可达**：`desktop/src-tauri/src/pet.rs:153` 建窗 `focusable(false)`（D41「不抢焦点」的刻意设计），窗口拿不到键盘事件。仅浏览器态可用 |
| 点菜单外关闭 | `on_pointerdown`，`window` capture pointerdown | **部分可达**：点气泡/角色命中层/手柄能收到；点在**桌面**（窗口之外）收不到任何事件——窗口本身不激活，pointer 不进我们的 WebView |
| 选一档 | `choose()` 内 `emit('close')` | 可达，但**语义错位**：想关掉菜单却被强制改了形象尺寸 |

⇒ 结果：真壳里唯一稳定的退出方式是「改一个档位」。

新增：模板首行一个 `role="menuitem"` 的 ✕ 按钮，`@click="emit('close')"`，样式与 `.pet-size__item` 同族（同一 `--radius-md` / `--fs-sm` / `--accent 14%` hover 底），靠右对齐放在档位之上；`aria-label="关闭尺寸菜单"`。同时在文件头注释里写清「真壳可达性」——**为什么必须有个肉眼可见的关闭按钮**，否则后来者会以为 Esc 那条路是好的。

`pointerdown` 捕获与 ✕ 的 `click` 不冲突：✕ 在 `root` 内，`el.contains(t)` 命中即 return，不触发「点外关闭」，随后 `click` 正常 emit。

## 三、验收

### V-1 · 只动了一个文件 —— **按 Lane B 白名单成立，但原始判据在多泳道同检出下已不可满足**

```
$ git diff --stat -- frontend/src/components/pet/
 frontend/src/components/pet/PetSizeMenu.vue | 36 ++++++++++++++++++++++++++++-
 frontend/src/components/pet/types.ts        | 11 +++++++++
 2 files changed, 46 insertions(+), 1 deletion(-)
```

如实说明：`types.ts` 的 +11 **不是 Lane B 的产出**，它属并行泳道 Lane A（PET-14 扩 `PetState`），见 `PET-Wave4-派发说明.md` §4 所有权矩阵。卡 §4 写 V-1 时假设单泳道独占检出，多泳道同检出下该判据必须按文件归属解释，**不能据此判 Lane B 越界**。Lane B 自己的 diff 严格只有 `PetSizeMenu.vue` 一个文件。

### V-2 · 零 Rust 改动

```
$ git diff --stat -- desktop/
(无输出)
```

### V-3 · 类型检查（门禁 G-1）

```
$ cd frontend && npm run type-check
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit

EXIT=0（0 error）
```

注：这条是主控在 Lane B 与 Lane C **都落地之后**复跑的（泳道智能体当时报的「Voice.vue 2 个 error」是 Lane C 正在改同一检出造成的中间态，非 Lane B 缺陷）。因此它同时覆盖 `PetSizeMenu.vue` 与 Lane A/C 的改动。

### V-4 · 关闭按钮存在且只依赖指针

```
$ grep -c "pet-size__close" frontend/src/components/pet/PetSizeMenu.vue
4                              # 模板 class + 样式块 2 条选择器 + 注释 1 次，≥2 命中
$ grep -c 'aria-label="关闭尺寸菜单"' frontend/src/components/pet/PetSizeMenu.vue
1
```

按钮上**没有**任何键盘依赖：只有 `@click`，`type="button"`，未参与 `LEVELS` 的 `menuitemradio` 组（用 `role="menuitem"`），不会被 `aria-checked` 语义误当成档位。

### V-5 · 契约未退化

```
$ grep -n "ratio: 0.3\|ratio: 0.5\|ratio: 1\|ratio: 1.5" …PetSizeMenu.vue
17:  { ratio: 0.3, label: '30%' },
18:  { ratio: 0.5, label: '50%' },
19:  { ratio: 1, label: '100%' },
20:  { ratio: 1.5, label: '150%' }

$ grep -c 'role="menuitemradio"' …PetSizeMenu.vue   → 1
$ grep -c ':aria-checked'        …PetSizeMenu.vue   → 1
$ sed -n '81,84p' …PetSizeMenu.vue                  → function rect(): Rect | null { … 未改
```

`LEVELS` 四档字面量、`menuitemradio` + `:aria-checked` 单选语义、`rect()` 命中区上报函数体**全部逐字未动**；`defineExpose({ rect })` 未动；父级 `PetWindow.vue` 的 `left/top` 传入方式未动（本卡不需要动它，卡 §5 的第二条停手条件未触发）。

### V-6 · 真壳可达性 —— **待主控 G-5 复跑**

浏览器态（:5175）能验证「点 ✕ 菜单消失」这一段逻辑，但本卡要证的恰恰是**真壳里键盘焦点缺失时是否仍可点**：需要 `npm run tauri dev` + Alt+Space 唤出浮窗 + 右键形象 + 点 ✕，并确认 WebView2 在 `WS_EX_NOACTIVATE` 下确实收得到 `click`。

Lane B 智能体当时在浏览器态打开过菜单（并因此把一个开发 JWT 落到了 :5175 的 localStorage，见 §五），**这不能当真壳证据**。按证据纪律，本卡不声称真壳通过：真壳点击可达性 = **未实测**，随 G-5 的 J 项一起跑。

## 四、未闭合项

1. **真壳点击可达性未证**（V-6）。这条有真实失败面：若 WebView2 在 `WS_EX_NOACTIVATE` 下连指针 `click` 都不派发到 DOM（只派发 hit-test 透明层），那 ✕ 一样点不动，届时必须动 Rust——正是卡 §5 第一条停手条件，超本卡前提，需主控裁决。**当前实现假定 click 可达，依据是既有代码已在同窗口用 `@click` 驱动 `choose()` 与拖拽手柄并工作正常**（`report/PET-1-*.md` 口径），属推断而非实测。
2. **点桌面关闭仍不可达**：本卡只补了「窗口内的显式出口」，没有解决「点了菜单外、窗口外」。要真正闭环得让 Rust 侧监听全局指针或给窗口加透明命中扩展层，超出「零 Rust 改动」前提，未做。
3. `LEVELS` 与 `PetSizeRatio` 联合类型仍是两处定义（`components/pet/types.ts` 与本文件），本卡未合并——不属本卡范围。

## 五、卫生项（主控处理，非本卡功能）

Lane B 智能体在浏览器态验证时把 `verbot_token`（**开发环境 JWT**）写进了 :5175 的 localStorage，并在 `.run/wave4-B-jwt.txt` 落了同一枚 token 的明文。主控处理：

- `.run/wave4-B-jwt.txt` 已删除（`.run/` 本身 gitignored，未进版本库）。
- **浏览器 localStorage 里的那份仍在**，需手动清理或等过期；这是开发 token，风险有限，但和历史上 `.run/cdp-token.txt` 同一形态的问题，不再重复发生：派发说明 §8 已要求后续泳道「不得把 token/密钥写进 `.run/` 或报告」。

## 六、改动文件清单

| 文件 | 改动 |
|---|---|
| `frontend/src/components/pet/PetSizeMenu.vue` | +35/−1：文件头「真壳可达性」说明 +3 行注释、模板 ✕ 按钮 7 行、`.pet-size__close` 样式块 22 行（含注释） |
| `doc/电子规划/p4/report/PET-15-报告.md` | 本报告 |

对照卡 §1 白名单：**只多出一个报告文件，无越界改动。**

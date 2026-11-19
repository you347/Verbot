# PET-29 · Lane A · 演出/鼠标牵引分离 + settle 回默认 + overlay 消费钩子

> Wave7 phase1（∥ B/C）。契约见 `PET-Wave7-派发说明.md` §1（逐字遵守）。
> 白名单：`frontend/src/components/VoiceAvatar.vue`、`frontend/tests/pet-gaze-settle.spec.ts`(新)。
> 禁令：不 commit/push/stash/checkout/reset/clean；不重启/kill/起真壳；不 mock；不碰白名单外文件；不碰物理输出参数；不新增 LLM。

## 背景（取证）
`VoiceAvatar.vue:532-537` `if(pointer.active)` 整帧覆写 `ParamAngleX/Y/EyeBallX/Y`，把情绪姿势（shy `AngleX=-12`、sad `AngleY=-8`）抹掉 → 演出时被鼠标牵引打架。用户口径：无演出时跟随鼠标保持原样；有演出时暂停牵引、先回默认姿态再演；回默认后恢复牵引。

## 动作
1. inject 两个冻结通道（带默认值，无 provider 照常）：`'pet:motion-active'`(Ref<boolean>,默认false)、`'pet:motion-overlay'`(Ref<Record<string,number>|null>,默认null)。字符串常量，不放 types.ts。
2. 定义 `performing = pet_emotion!=='neutral' || props.state!=='idle' || motion_active`。
3. gaze 门控：performing 时**跳过** :532-537 pointer 块；非 performing 保持原语义逐字不变。
4. settle：记录 performing 跳变时刻；idle→performing 后前 `SETTLE_MS=180`ms 目标=base idle 姿势（`pose_of('idle')`+expression，不含 emotion/overlay）且 gaze 贡献归零；180ms 后才应用 emotion/overlay。用现有 frame 时钟，不另起循环。
5. overlay 合并：目标合并顺序 pose_of→expression_of→emotion_of→**overlay(最后)**。overlay 非 null 时其键覆盖同名；overlay 为 null 时把「overlay 曾写过的键」归还 base（维护一个 MOTION_KEYS 并集或逐帧 base 回填，参照 EMOTION_KEYS 归还，防残值）。
6. 保留不动：excited 减幅摆动(:540-542)、口型(:545-556)、眨眼(:558-560)、缓动0.14(:564)、EMOTION_KEYS 归还、POSTURE_PARAMS/reduced-motion 语义。
7. 新增源码门禁 `tests/pet-gaze-settle.spec.ts`（不 import .vue，读源码断言）：
   - pointer gaze 块被 performing 门控包裹（`if (pointer.active)` 之前/之内有 performing 判否）；
   - 存在 SETTLE_MS=180 与 settle 分支；
   - overlay 合并在 emotion 之后（顺序断言）；
   - overlay null 归还逻辑存在；
   - 既有 excited/口型/眨眼/缓动/EMOTION_KEYS 字符串仍在（不回归）。

## 验收
- V-1 门禁全过；既有 pet-idle-emit/pet-task-state/pet-emotion-store 不回归。
- V-2 真壳（主控跑）：pointer.active 时派 sad/shy，AngleX/Y 跟随情绪非指针；回 idle 指针移动恢复跟随。
- V-3 settle 前 180ms 读数趋近 base idle；overlay 结束无残值。
- V-4 浏览器直开（无 provider）照常渲染、不抛错。

## 停手
需改冻结契约/碰物理参数/碰白名单外文件/需换模型 → 停手回报主控。
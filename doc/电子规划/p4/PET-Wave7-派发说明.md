# PET Wave7 派发说明 —— 演出/鼠标牵引分离 + 肢体动作 clips + 启动 greet

> 主控冻结契约。四卡白名单互不重叠；A/B/C 三相并行（phase1），D 集成（phase2，等 A+B+C 合入）。
> 子智能体只改白名单内文件；**禁止** git commit/push/stash/checkout/reset/clean、禁止重启/kill 服务、禁止起真壳、禁止 mock/浏览器态冒充真机。提交与真壳验收由主控统一做。
> 依据：用户裁决 2026-11-20（演出时暂停鼠标牵引、先回默认再演；启动微笑鞠躬/摆动问好；**不换模型**）。

## 0. 取证结论（前提核定，禁止推翻）

| 事实 | 证据 | 结论 |
|---|---|---|
| gaze 覆写打架 | `VoiceAvatar.vue:532-537` `if(pointer.active)` 整帧覆写 `AngleX/Y/EyeBallX/Y` | 真 bug：抹掉 shy `AngleX=-12`、sad `AngleY=-8`。需门控 |
| 无抬臂/挥手姿态参数 | `hutao.cdi3.json`：Hands X/Y=Param6/5/7/33/34/35、Sleeves=Param81-84、指呼吸=Param8-12/43 全在 Physics X/Y 组 | **真·抬手挥手不可行** |
| 手/袖=物理输出 | `hutao.physics3.json:729-760` PhysicsSetting9 Input=BodyAngleX/Z → Output=Param6/5/7 | 每帧被物理覆写，只能由头/身间接带动，**禁止直接摆** |
| 无官方动作 | 目录仅 moc3/model3/physics3/cdi3，无 `.motion3.json` | 只能程序化关键帧 |

⇒ 本波「带肢体大动作」= 程序化关键帧驱动**头/身/呼吸/表情**，物理自然带动手/袖/发/披风摆动。启动 greet=微笑+鞠躬/点头+身体摆动。**不做模型 swap**（用户已裁决）。

## 1. 冻结契约（四卡共同遵守，逐字对齐）

### 1.1 参数白名单（= VoiceAvatar `current` 的 20 键，clips/overlay 只允许这些）
```
ParamMouthOpenY ParamMouthForm ParamEyeLOpen ParamEyeROpen ParamEyeLSmile ParamEyeRSmile
ParamAngleX ParamAngleY ParamAngleZ ParamEyeBallX ParamEyeBallY
ParamBrowLForm ParamBrowRForm ParamBrowLAngle ParamBrowRAngle Param37 Param38
ParamBreath ParamBodyAngleX ParamBodyAngleZ
```
**禁**：物理输出 Param6/5/7/33/34/35/81/82/83/84/8/9/10/11/12/43 及任何 `*2`（AngleX2/BodyAngleZ2 等）。越界=停手。

### 1.2 clip schema + 采样器（Lane B 实现，C/D 消费）
```ts
export interface ClipKeyframe { t: number; v: number; ease?: 'linear'|'in'|'out'|'inout' } // t=ms
export interface MotionClip { id: string; duration_ms: number; tracks: Record<string, ClipKeyframe[]> } // keys⊂白名单
export function sample_clip(clip: MotionClip, t_ms: number): Record<string, number> // 纯函数零IO
export const CLIPS: Record<string, MotionClip> // 至少 greet/nod/bow/sway
```
采样语义：t<首帧→首帧值；t>末帧→末帧值；帧间按 ease 插值；t≥duration→末帧值。纯函数、可单测。

### 1.3 player API（Lane C 实现，D 消费）
```ts
export interface MotionPlayer {
  active: Ref<boolean>;                      // 播放中=true
  overlay: Ref<Record<string, number>|null>; // 当前采样值；空闲=null
  play(id: string): boolean;                 // 未知 id / reduced-motion → false；可打断替换当前 clip
  stop(): void; dispose(): void;
}
export function useMotionPlayer(clips?: Record<string, MotionClip>): MotionPlayer
```
runner 用自有 rAF（独立于 avatar frame），document hidden 暂停，dispose 清 rAF；reduced-motion 时 play 恒 false。

### 1.4 inject 通道（字符串常量；types.ts 保持零运行时代码，不放 Symbol）
```
'pet:motion-active'  : Ref<boolean>                  默认 false
'pet:motion-overlay' : Ref<Record<string,number>|null> 默认 null
```
PetWindow(D) provide；VoiceAvatar(A) inject 带默认值（无 provider/浏览器态照常渲染）。

### 1.5 VoiceAvatar 合并顺序 + gaze 门控 + settle（Lane A 实现）
- 目标合并：`pose_of(state)` → `expression_of` → `emotion_of` → **motion overlay（最后，可覆盖同名）**。
- `performing = pet_emotion!=='neutral' || props.state!=='idle' || motion_active`。
- performing 时**跳过** :532-537 的 pointer gaze 块；idle→performing 跳变后先 **SETTLE_MS=180ms** 目标=base idle 姿势（不含 emotion/overlay）且 gaze 归零，之后再应用 emotion/overlay（=「先回默认再演」）。
- performing→(idle+neutral+无clip) 恢复 pointer gaze（原语义不变）。
- overlay 为 null 时必须把 overlay 曾写过的键**归还** base（参照 EMOTION_KEYS 归还逻辑，防残值）。
- 保留：excited 减幅摆动(:540-542)、口型(:545-556)、眨眼(:558-560)、缓动 0.14(:564)、EMOTION_KEYS 归还。

### 1.6 启动 greet 触发（Lane D）
PetWindow 每次 mount 的「首次可见」（mount 自叫醒 / 首个 pet://visible true）→ `player.play('greet')` **仅一次/mount**；reduced-motion 不播；不在每次 visible toggle 重播。greet clip 含微笑+鞠躬/点头+身体摆动（B 设计）。

## 2. Lane 划分与白名单

| 卡 | Lane | 白名单 | 相位 |
|---|---|---|---|
| PET-29 | A | `frontend/src/components/VoiceAvatar.vue`、`frontend/tests/pet-gaze-settle.spec.ts`(新) | 1 ∥ |
| PET-30 | B | `frontend/src/components/pet/motionClips.ts`(新)、`frontend/tests/pet-motion-clips.spec.ts`(新) | 1 ∥ |
| PET-31 | C | `frontend/src/components/pet/useMotionPlayer.ts`(新)、`frontend/tests/pet-motion-player.spec.ts`(新) | 1 ∥ |
| PET-32 | D | `frontend/src/views/PetWindow.vue`、`frontend/tests/pet-greet-wire.spec.ts`(新) | 2（等A+B+C） |

D 只碰 PetWindow（provide player + greet 触发），**不碰 VoiceAvatar**（A 已消费 overlay）→ 无同文件冲突。

## 3. 全局约束
1. 不新增 LLM 调用；motion 纯程序化。
2. 不碰物理输出参数（§1.1 禁表）；不重建 capabilities.json；不跑 cargo build 对齐文档。
3. 不破坏 PET-14 情绪链 / EMOTION_KEYS 归还 / excited 摆动 / 口型 / 眨眼 / 穿透 / 吸附。
4. reduced-motion：clips 不演（play false），gaze 门控仍生效。
5. 测试不得 import `.vue`（vitest 配置禁令）→ A/D 用**源码门禁**（参照 pet-idle-emit.spec.ts），B/C 用纯函数单测。
6. 子智能体不重启/不重建/不起真壳；真壳验收主控做。
7. 停手条件：白名单越界、需改冻结契约、需碰物理参数、需换模型 → 停手回报主控。

## 4. 主控集成验收（phase2 后）
- 真壳 reload → 启动 greet 播放：截图序列证明微笑+鞠躬+手/袖物理摆动；greet 仅一次/mount。
- CDP `Input.dispatchMouseEvent` 真实移动指针使 pointer.active=true → 派 sad/shy → 断言 `AngleX/Y` 跟随情绪而非指针（gaze 已暂停）；回 idle 后指针移动 → AngleX/Y 跟随指针（gaze 恢复）。
- settle：idle→performing 前 180ms 读数趋近 base idle。
- overlay 结束无残值（归还）。
- 门禁：A/B/C/D 单测+源码门禁全过；既有 pet-idle-emit/pet-task-state/pet-emotion 不回归。
- 披露：bob/跳感因白名单无 BodyY 仅能 subtle；真挥手不可行（已裁决不做）。

## 5. 停手与回报
任一卡触发停手条件 → 立即停、保留现场、回报主控，不自行扩白名单/改契约。
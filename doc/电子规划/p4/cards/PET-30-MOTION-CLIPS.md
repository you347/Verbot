# PET-30 · Lane B · 程序化动作 clips（纯关键帧数据 + 采样器）

> Wave7 phase1（∥ A/C）。契约见 `PET-Wave7-派发说明.md` §1.1/§1.2（逐字遵守）。
> 白名单：`frontend/src/components/pet/motionClips.ts`(新)、`frontend/tests/pet-motion-clips.spec.ts`(新)。
> 禁令：不 commit/push/stash/checkout/reset/clean；不重启/kill/起真壳；不 mock；不碰白名单外；**不碰物理输出参数**；不新增 LLM；不 import .vue/组件（纯 TS 模块）。

## 背景（取证）
模型无抬臂/挥手姿态参数；手/袖=物理输出（physics3.json:729-760），只能由头/身运动间接带动。无 .motion3.json。故「带肢体大动作」= 关键帧驱动头/身/呼吸/表情，物理自然带动手/袖/发/披风。用户裁决：鞠躬/摆动问好，不换模型。

## 动作
1. 实现冻结 schema：`ClipKeyframe{t,v,ease?}`、`MotionClip{id,duration_ms,tracks}`、`sample_clip(clip,t_ms)`、`CLIPS`。
2. `sample_clip` 纯函数零 IO：t<首帧→首帧值；t>末帧→末帧值；帧间按 ease(linear/in/out/inout) 插值；t≥duration→末帧值；tracks 键⊂白名单（§1.1）。
3. 设计 ≥4 个 clip（键只许白名单 20 键）：
   - `greet`（启动问好，~2000-2400ms）：微笑（MouthForm≈0.7、EyeLSmile/RSmi≈0.8、BrowLForm/RForm≈0.2、Param37≈0.3）+ 鞠躬/点头（AngleY 先负向≈-12~-16 再回 0）+ 身体摆动（BodyAngleZ/BodyAngleX 正弦式关键帧侧摆→物理带手/袖摆）+ 呼吸起伏。结尾回中性（各键回 0/基线），避免残值。
   - `nod`（点头，~900ms）：AngleY 两次小幅负向振荡回 0。
   - `bow`（鞠躬，~1400ms）：AngleY 负向≈-16 + BodyAngleZ 微倾 + 保持→回 0。
   - `sway`（侧摆/招手感的身体摆动，~1600ms）：BodyAngleZ + AngleZ 左右交替→物理带手/袖侧摆。
   - 可选 `bob`（跳感，subtle）：仅白名单内 Breath/AngleY 小幅；**披露**白名单无 BodyY，bob 只能 subtle，不承诺真跳。
4. 每个 clip 末帧必须回基线（0 或 idle 基线），保证 overlay 结束归还后无残值。
5. 单测 `tests/pet-motion-clips.spec.ts`：
   - 采样边界（t<0/首帧前/帧间/末帧后/≥duration）逐 ease 正确；
   - 所有 CLIPS 的 tracks 键⊂白名单（断言无物理输出/无 *2）；
   - 每 clip 末帧=基线（残值防护）；
   - greet 含微笑键与鞠躬键（MouthForm/EyeSmile/AngleY 存在且 AngleY 有负向帧）；
   - duration_ms 与末帧 t 一致；纯函数多次调用同输入同输出。

## 验收
- V-1 单测全过；键白名单零越界。
- V-2 greet/nod/bow/sway 语义符合动作 3（微笑+鞠躬+摆动）。
- V-3 末帧回基线（无残值）。
- V-4 模块零 IO/零 LLM/零组件依赖（可被 C/D 直接 import）。

## 停手
需碰物理参数/需换模型/需改 schema/白名单越界 → 停手回报主控。
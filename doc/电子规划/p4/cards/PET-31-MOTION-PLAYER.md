# PET-31 · Lane C · 动作时间线 runner（useMotionPlayer）

> Wave7 phase1（∥ A/B）。契约见 `PET-Wave7-派发说明.md` §1.2/§1.3（逐字遵守）。
> 白名单：`frontend/src/components/pet/useMotionPlayer.ts`(新)、`frontend/tests/pet-motion-player.spec.ts`(新)。
> 禁令：不 commit/push/stash/checkout/reset/clean；不重启/kill/起真壳；不 mock 真壳；不碰白名单外；不碰 VoiceAvatar/PetWindow（集成是 D）；不新增 LLM。

## 背景
clips（B）是纯数据+采样器；需要一个 runner 把 clip 随时间采样成 overlay 供 VoiceAvatar(A) 消费，并暴露 active 供 gaze 门控。runner 独立于 avatar frame，自有 rAF。

## 动作
1. 实现冻结 API：`useMotionPlayer(clips?=CLIPS): MotionPlayer{active,overlay,play,stop,dispose}`。
2. `play(id)`：未知 id→false；`prefers-reduced-motion: reduce`→false（不演姿势）；否则启动/替换当前 clip（可打断），active=true，记录 start=now。
3. runner：自有 rAF 循环；每帧 `t=now-start`；`overlay=sample_clip(clip,t)`；`t>=duration_ms`→结束：active=false、overlay=null、停 rAF。document hidden 暂停（不推进 t 或暂停采样，恢复继续），dispose 清 rAF+置 idle。
4. 时钟/调度可注入以便单测：接受可选 `{ now?:()=>number, raf?:(cb)=>handle, caf?:(h)=>void }`（默认 performance.now/requestAnimationFrame/cancelAnimationFrame）。
5. overlay/active 用 vue `ref`；模块不 import .vue/组件，仅 import vue ref + motionClips(B 冻结 schema)。
6. 单测 `tests/pet-motion-player.spec.ts`（fake now/raf 手动泵帧）：
   - play 未知 id→false、overlay 保持 null；
   - reduced-motion→play false；
   - play 后泵帧：overlay 随 t 变化=sample_clip 值；active=true；
   - t≥duration→active=false、overlay=null、rAF 停止；
   - 打断：play(greet) 中途 play(nod)→overlay 切到 nod、start 重置；
   - stop/dispose→idle+清 rAF；
   - hidden 暂停不推进。

## 验收
- V-1 单测全过（手动泵帧，不依赖真 rAF/真壳）。
- V-2 API 与 §1.3 逐字一致（active/overlay/play/stop/dispose）。
- V-3 reduced-motion 恒 false；dispose 无孤儿 rAF。
- V-4 不碰 VoiceAvatar/PetWindow（零集成，留 D）。

## 停手
需改 API/需碰组件/需改 schema → 停手回报主控。
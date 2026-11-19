# PET-32 · Lane D · 集成：PetWindow provide player + 启动 greet 触发

> Wave7 phase2（等 A+B+C 合入后派）。契约见 `PET-Wave7-派发说明.md` §1.3/§1.4/§1.6（逐字遵守）。
> 白名单：`frontend/src/views/PetWindow.vue`、`frontend/tests/pet-greet-wire.spec.ts`(新)。
> **不碰 VoiceAvatar.vue**（A 已消费 overlay/gaze 门控）；不碰 motionClips/useMotionPlayer 实现（B/C）。
> 禁令：不 commit/push/stash/checkout/reset/clean；不重启/kill/起真壳；不 mock；不碰白名单外；不新增 LLM。

## 背景
A 已让 VoiceAvatar inject `'pet:motion-active'/'pet:motion-overlay'` 并门控 gaze/合并 overlay；B 提供 CLIPS；C 提供 useMotionPlayer。D 负责在 PetWindow 实例化 player、provide 两通道、并在「启动首次可见」播一次 greet。

## 动作
1. import `useMotionPlayer`(C) 与 `CLIPS`(B)；setup 内 `const player = useMotionPlayer(CLIPS)`。
2. provide 冻结通道：`provide('pet:motion-active', player.active)`、`provide('pet:motion-overlay', player.overlay)`（字符串常量，与 A inject 同名；不放 types.ts）。
3. 启动 greet **仅一次/mount**：加 `let greeted=false`；在 mount 自叫醒（现有 `invoke('pet_set_visible',{visible:true})` 处）或首个 `pet://visible` visible=true 回调里：`if(!greeted){greeted=true; player.play('greet')}`。reduced-motion 时 play 恒 false（C 保证），不另判。后续 visible toggle **不重播**。
4. `onBeforeUnmount` 增 `player.dispose()`（清 rAF，无孤儿）。
5. 不改动既有：MAP/情绪链/try_emotion/冷却/回落/命中区上报/尺寸档位/穿透/自叫醒默认显示。
6. 源码门禁 `tests/pet-greet-wire.spec.ts`（不 import .vue）：
   - provide 两 key 存在且指向 player.active/overlay；
   - greeted 一次性守卫存在（play('greet') 在 !greeted 分支内）；
   - onBeforeUnmount 含 player.dispose()；
   - 既有自叫醒 `pet_set_visible` 与情绪/上报字符串仍在（不回归）。

## 验收
- V-1 门禁全过；既有 pet-idle-emit/pet-task-state/pet-emotion 不回归。
- V-2 真壳（主控跑）：reload → greet 播一次：截图序列证明微笑+鞠躬+手/袖物理摆动；greet 期间 motion_active=true（gaze 暂停）；结束 overlay=null、gaze 恢复；再次 toggle visible 不重播。
- V-3 浏览器直开（无 __TAURI__）照常渲染、player 不抛错。
- V-4 dispose 无孤儿 rAF。

## 停手
需碰 VoiceAvatar/需改契约/需改 B/C 实现 → 停手回报主控。
（「右键演示菜单」不在本卡白名单，留未来卡，勿扩。）
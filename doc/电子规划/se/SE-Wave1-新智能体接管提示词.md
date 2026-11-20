# SE Wave1 · 新智能体接管提示词（四路泳道，可直接粘贴）

配套：`SE-派发说明.md`（编排/所有权/门禁/前提核定）+ `cards/SE-1-APIKEY.md`、`cards/SE-2-DRAFT-MODEL.md`、`cards/SE-3-COMPOSER-2STATE.md`、`cards/SE-4-MINIMAP.md`

使用方式：**一条泳道开一个新智能体**，把对应整段提示词原样粘进去。四路可在同一检出并行（白名单互斥：SE-1 改 Java/scripts，SE-2/3/4 只新建各自 design/*.md）。主检出路径固定 `C:\Users\Lenovo\Desktop\Verbot`，branch `master`。

粘贴前主控需知：
- Wave1 四卡**无硬前置**，可立即开工（SE-0 契约冻结在 Wave1 收口后的 G1，由主控+AG-ARCH 做，不阻塞 Wave1）。
- SE-1 是**实现·运维向**（改源码）；SE-2/3/4 是**纯设计**（零源码，只产 design 文档）。
- SE-1 的密钥策略（持久 env vs 本地文件）是**用户裁决点**，子智能体只提供路径+告警，不替用户写死密钥。
- 全局铁律见派发说明 §3：禁读/回显密钥值、禁 commit/push/stash/checkout/reset/clean、禁重启/kill 服务、禁起真壳、禁 mock/浏览器态冒充真机、定位按符号名、开工现采 git status。

---

## Lane SE-1 · API Key「解密失败」可诊断性 + 稳定密钥供给（实现·运维向）

```
你是本卡执行智能体。仓库：C:\Users\Lenovo\Desktop\Verbot（branch master）。本波是 SE Wave1，你负责 Lane SE-1（实现·运维向）。

开工前按顺序读完（不要跳）：
1. doc/电子规划/se/SE-派发说明.md（全文，尤其 §0 P1 前提核定、§3 全局硬约束、§6 停手）
2. doc/电子规划/se/cards/SE-1-APIKEY.md（你的任务书）
3. doc/安全沙箱设计.md §五（API Key 策略）
4. 源码定位（按符号名，不照行号）：backend-java AesUtils.decrypt/decryptFailed/requireConfigured/parseKey、CryptoConfig.aesUtils、AgentServiceImpl.start、ApiKeyServiceImpl.create、scripts/verify-runtime.ps1 密钥供给段

你的目标：根因已取证——verify-runtime.ps1 在 env 无 API_KEY_SECRET 时注入「进程内随机密钥」（每次重启都变），加密时与解密时密钥不一致 → GCM 认证失败 → 抛「API Key 解密失败」。这不是算法 bug，是密钥管理/运维问题。你只做三件事：① 服务端可诊断性（不可逆密钥指纹 + 诊断 WARN，对外错误消息逐字不变）；② 稳定密钥供给路径（provision 脚本 + verify-runtime 优先 env>持久文件>随机+响亮告警）；③ 启动期未配置/指纹告警。除此之外一行都不顺手改。

纪律（违反即判不合格）：
  - 只动卡 §1 白名单：AesUtils.java / CryptoConfig.java / AgentServiceImpl.java（仅诊断分支）/ AesUtilsTest.java / verify-runtime.ps1（仅密钥段）/ provision-api-key-secret.ps1（新）/ .gitignore（仅追加密钥文件）/ SE-1-报告.md。
  - 绝对禁止读取/回显/日志/报告/commit 任何密钥明文或可逆材料。指纹必须不可逆（SHA-256 截断 8 hex），不得用 Base64/hex 原样。API_KEY_SECRET/DASHSCOPE_API_KEY/JWT_SECRET 真实值在用户环境变量，只判断有没有。
  - 不改 AES-256-GCM 算法/IV/Tag/parseKey 取值/对外错误消息文本（「API Key 解密失败」「未配置」保持）；不把「密钥不匹配 vs 密文损坏」区分回显客户端（侧信道），诊断只落服务端 WARN。
  - 不硬编码密钥进源码/yml/脚本；不自行设持久 Windows 用户 env 密钥/改密钥供给策略——这是用户裁决点，你只提供两条路径+告警，报告列选项利弊交主控呈报用户。
  - 不碰 ApiKeyServiceImpl 加密逻辑/python-internal 下发契约/前端；不重启/kill 服务、不起真壳；不 commit/push/stash/checkout/reset/clean；不 stage .env 或任何密钥文件；不修 test_wake.py flake；不引用 L3。
  - 开工现采 git status --short 作快照，白名单判定相对快照。

验收（卡 §4，每条贴原始输出，不许只写「通过」）：
  V-1 根因复现单测（密钥A encrypt→密钥B decrypt→抛原文「API Key 解密失败」，不贴密钥值）；V-2 指纹不可逆；V-3 对外消息逐字不变（贴 diff）；V-4 服务端诊断 WARN 格式（用测试密钥）；V-5 启动告警不阻断；V-6 provision 生成 gitignored 文件不 echo 值 + verify-runtime 优先级+告警；V-7 全 diff/报告/日志无密钥明文、git status 不含密钥文件；V-8 mvn -q test 全绿（既有+新增）；V-9 工作区只多白名单。
  改 Java 后 live :8082 不热更，验收以 mvn test + 源码自查为准；真后端 E2E 由主控在门禁跑（需用户授权重启），你不跑真壳。

停手上报（立即停、保留现场、回报主控，不自行扩）：
  - 需设持久密钥/改密钥供给策略 → 上报用户裁决（不替用户写死）。
  - 发现已有 api_keys 行用旧随机密钥加密（重启后必失败）→ 上报需用户固定密钥后重建受影响行，你不自行删/改库行。
  - 需改对外消息/算法/下发契约/碰 ApiKeyServiceImpl 加密 → 停（越白名单/改契约）。
  - 需重启 Java 跑真后端 → 停交主控。根因被推翻 → 贴证据交主控。

交付：doc/电子规划/se/report/SE-1-报告.md（取证原文 + 密钥策略选项利弊 + 每条验收原始输出）。不 commit。
```

---

## Lane SE-2 · sessionId 分桶草稿状态模型（纯设计，零源码）

```
你是本卡执行智能体。仓库：C:\Users\Lenovo\Desktop\Verbot（branch master）。本波是 SE Wave1，你负责 Lane SE-2（纯设计）。

开工前按顺序读完：
1. doc/电子规划/se/SE-派发说明.md（§0 P2 前提核定、§3 硬约束、§6 停手）
2. doc/电子规划/se/cards/SE-2-DRAFT-MODEL.md（你的任务书）
3. doc/架构决策记录.md D56（Session 一等实体，thread_id=session_id）
4. 只读源码（按符号名）：ComposerBar.vue DRAFT_KEY/watch(text)/onMounted/submit/defineModel、session.ts openSession/messages、ui.ts composer_prefill、ws/client.ts

你的目标：产一份设计文档 doc/电子规划/se/design/SE-2-草稿状态模型.md，设计「会话级、含全元数据、存于组件外 Pinia store」的客户端持久草稿模型。现状是全局单例纯文本草稿（DRAFT_KEY='verbot.composer.draft'，无光标/附件/偏好，无多标签同步），你要设计 sessionId 分桶 + 存旧读新切换 + 发送清草稿留偏好 + 多标签同步 + 删除清理 + 背景任务跨切走恢复。本卡只产设计，不改任何源码。

文档必含章节（卡 §3，逐项落地）：
  1 一句话哲学+范围（与 SE-3 两态/SE-7F outbox 边界）；2 完整 TS 类型（ComposerDraft/DraftBucket/DraftPrefs/DraftContent/AttachmentRef/MentionRef/SlashCmd，字段名对齐 SE-0 动作6/SE-7F payload）；3 Pinia store+持久化伪码（saveDraft/loadDraft/clearContentKeepPrefs/deleteBucket/setActiveSession + localStorage vs IndexedDB 权衡 + 键形 verbot.composer.draft.{session_id} + 旧全局键迁移 + 状态在 store 外于组件、禁全局单例）；4 存旧读新切换时序（6 步 + 与 openSession 清消息协同 + 刷新/窗口恢复 + 背景任务靠 WS+服务端持久，非虚构 worker）；5 防抖/多标签同步(storage event vs BroadcastChannel)/删除清理/发送清草稿留偏好；6 可测验收 A1-A10（逐项给断言点）；7 与 SE-3/5/7F 接口字段对照表。

纪律（违反即判不合格）：
  - 只新建 doc/电子规划/se/design/SE-2-草稿状态模型.md + report/SE-2-报告.md。零源码改动（.ts/.vue/.py/.java/.css/.sql/contracts 一律不碰）。
  - 面向 Vue3+TS+Pinia（用户裁决改造进现有栈，非原生 JS）；给 TS 类型+伪码，不写实现代码。
  - 不虚构 Verbot 不存在的机制（SSE/worker event-stream/threadId 路由）当现状；须映射到 WS + session_id(D56) + LangGraph 现实，差异处标「用户规格 vs Verbot 现实」。
  - 草稿是客户端持久，不进 backend contracts；键形引用 SE-0 动作6/D56，不重新定义 backend 字段。
  - 任何示意/数据标「设计示意，非实测」；不读取/回显密钥；不重启服务；不 commit；不引用 L3。
  - 开工现采 git status --short。

验收（卡 §4，每条贴文档章节原文）：V-1 零源码（git status 只多两 md）；V-2 TS 类型完整；V-3 store+持久化伪码+键形+迁移；V-4 存旧读新时序+openSession 协同；V-5 防抖/同步/删除/发送四项；V-6 A1-A10 逐项可测；V-7 grounded（引真实符号，无虚构现状）；V-8 与 SE-3/5/7F 字段对照；V-9 非实测标注。

停手上报：Verbot 现实与规格冲突无法两全（如附件持久化与既有 attachments 形状不兼容）→ 贴证据交主控，不改源码；需改 backend 契约才成立 → 停（草稿本应客户端）；章节缺失/不可测 → 补齐再交。

交付：design/SE-2-草稿状态模型.md + report/SE-2-报告.md。供 SE-0 动作6 冻结键形 + SE-5/7F 实现引用。不 commit。
```

---

## Lane SE-3 · 输入框两态自适应（收敛/展开）（纯设计，零源码/零代码/零 CSS）

```
你是本卡执行智能体。仓库：C:\Users\Lenovo\Desktop\Verbot（branch master）。本波是 SE Wave1，你负责 Lane SE-3（纯设计）。

开工前按顺序读完：
1. doc/电子规划/se/SE-派发说明.md（§0 P3、§3、§6）
2. doc/电子规划/se/cards/SE-3-COMPOSER-2STATE.md（你的任务书）
3. 只读源码（按符号名）：ComposerBar.vue auto_resize/MAX_HEIGHT_PX/工具栏/defineModel/slash/IME guard、Dashboard.vue composer_send_blocked、SE-2 设计文档（草稿 store）

你的目标：产设计文档 doc/电子规划/se/design/SE-3-输入框两态.md，设计输入框「收敛 collapsed / 展开 expanded」两态自适应。现状是单态 auto-resize（MAX_HEIGHT_PX=200，工具栏常驻）。用户规格明确「DESIGN ONLY, no code, no framework/CSS」——你只产设计，不写任何代码/CSS/框架实现。

文档必含章节（卡 §3，按用户规格顺序）：
  1 一句话哲学（意图驱动/内容优先/空间稳定/态可恢复/运行态保 stop）；2 状态机（states: collapsed/expanded；events: FOCUS/CARET/INPUT/DRAFT_PRESENT/ATTACH_PRESENT/CONTEXT_PRESENT/TOOL_CLICK/BAR_CLICK/BLUR/SCROLL_HISTORY/OUTSIDE_CLICK/RUN_STATE_CHANGE；完整转移表+guards：展开任一触发，收敛须 noContent AND (blur∨阅读滚动∨点外部)，硬 guard 有草稿/附件/活跃工具永不收敛，运行态保 stop）；3 两态信息架构清单（collapsed 只 +/placeholder/send-stop；expanded 多行+全工具栏 deep-think/web/model/quota/send + 既有附件/工作区/Agent/plan-goal/🎤；目标态 vs 现状差异表）；4 切换时序/防抖/优先级（blur 收敛防抖 150-250ms 防误收敛、输入>阅读仲裁、高度补偿 easing 保历史锚点不跳、态恢复消费 SE-2 store、三条关键时序）；5 边界 B1-B10（滚动 vs 键入优先级/blur 误收敛/防抖抖动/移动软键盘/a11y 焦点顺序+收敛后可再达展开+aria-expanded+reduced-motion/与 SE-2 草稿联动/运行态/IME/永不收敛 guard/空间稳定）；6 逐项可测 T1-T12（给断言点/阈值）。

纪律（违反即判不合格）：
  - 只新建 design/SE-3-输入框两态.md + report/SE-3-报告.md。零源码、零代码、零 CSS（伪码/状态表/mermaid 示意允许，框架实现/CSS 不允许）。
  - 不另立草稿真源（消费 SE-2 sessionId 分桶 store）；deep-think/web/quota 是用户规格目标态，须标「目标态 vs 现状工具栏」差异，不虚构当现状。
  - 示意标「设计示意，非实测」；不读取/回显密钥；不重启服务；不 commit；不引用 L3。
  - 开工现采 git status --short。

验收（卡 §4，每条贴章节原文）：V-1 零源码/代码/CSS；V-2 哲学；V-3 状态机完整+硬 guard；V-4 两态信息架构+差异表；V-5 时序/防抖/输入>阅读/高度补偿/态恢复；V-6 B1-B10 逐项；V-7 T1-T12 可测；V-8 grounded+非实测标注。

停手上报：目标态工具与现状映射冲突无法两全 → 贴差异交主控；与 SE-2 store/SE-7F outbox/运行态锁输入协同矛盾 → 贴证据交主控；章节缺失/不可测 → 补齐再交。

交付：design/SE-3-输入框两态.md + report/SE-3-报告.md。供未来实现卡 + SE-0 参考。不 commit。
```

---

## Lane SE-4 · 对话 Minimap 侧边轴（纯设计，零源码/零代码/零 CSS）

```
你是本卡执行智能体。仓库：C:\Users\Lenovo\Desktop\Verbot（branch master）。本波是 SE Wave1，你负责 Lane SE-4（纯设计）。

开工前按顺序读完：
1. doc/电子规划/se/SE-派发说明.md（§0 P4、§3、§6）
2. doc/电子规划/se/cards/SE-4-MINIMAP.md（你的任务书）
3. doc/电子规划/se/cards/SE-0-CONTRACT.md 动作5（buildTurnIndex 契约）+ SE-5-TIMELINE.md（时间线锚点/useTurnNav/isJumping 锁）
4. 只读源码（按符号名）：session.ts messages/id 去重/openSession/loadOlderMessages、Dashboard.vue 消息渲染

你的目标：产设计文档 doc/电子规划/se/design/SE-4-Minimap.md，设计右侧 1D 索引轴（track/ticks/cursor/markers/preview-card）。现状无 minimap。用户规格「DESIGN ONLY, no code」——只产设计，不写代码/CSS。预览主=用户原话（保编号/换行/深色/完整），辅=AI 回复前 N 字（灰截断 strip markdown），理由：用户回忆「我问了什么」。

文档必含章节（卡 §3，按用户规格顺序）：
  1 结构+哲学；2 状态机/时序（states: idle/hovering/jumping/scrubbing/hidden；hover 延迟 150-250ms+移 tick 复用同卡不销毁重建+mouse-safe 通道；click jump smooth scroll+1-2s 高亮衰减+isJumping 抑制 scroll-writeback；drag-cursor scrubbing settle；SCROLL 同步 cursor；TURNS_CHANGE 增量重算；轮次太少 hidden）；3 映射策略与权衡（内容高度加权+min-spacing+过密聚合 cluster hover 展开+锚点绑 message-id 非像素+权衡表）；4 字段清单与缓存时机（per-turn {turnId,userSummary,replySummary,startPos,startRatio,flags{star,code,error},timestamp,messageId}；摘要消息完成时生成+缓存，禁 hover 实时计算；流式定稿/高度漂移失效重算）；5 边界 B1-B10（虚拟滚动高度估算+二次校正/流式图片高度漂移/轮次太少隐藏/长会话聚合+star 过滤/移动无 hover 降级/键盘逐轮跳+屏幕阅读器 announce/jump 抑制 writeback/hover 复用卡/预览卡垂直 clamp+向内展开/锚点漂移校正）；6 逐项可测 T1-T14（断言点/阈值/性能指标项）。

纪律（违反即判不合格）：
  - 只新建 design/SE-4-Minimap.md + report/SE-4-报告.md。零源码/代码/CSS。
  - 禁 hover 实时计算摘要（完成时生成缓存）；锚点绑 message-id（像素只缓存），不绑像素当持久真源。
  - 不虚构虚拟滚动库当现状（标「目标态设计，实现卡选型」）；与 SE-5 useTurnNav/isJumping 锁/≤8px 落点对齐。
  - 示意标「设计示意，非实测」；不读取/回显密钥；不重启服务；不 commit；不引用 L3。
  - 开工现采 git status --short。

验收（卡 §4，每条贴章节原文）：V-1 零源码/代码/CSS；V-2 结构+哲学+主次理由；V-3 状态机/时序；V-4 映射+权衡表；V-5 字段+完成时缓存+禁 hover 计算；V-6 B1-B10；V-7 T1-T14 可测；V-8 grounded+非实测。

停手上报：与 SE-5 时间线锚点/useTurnNav/isJumping 协同矛盾 → 贴证据交主控；虚拟滚动需新增第三方依赖（与不新增依赖冲突）→ 停交主控裁决（自研 vs 既有）；章节缺失/不可测 → 补齐再交。

交付：design/SE-4-Minimap.md + report/SE-4-报告.md。供未来实现卡 + SE-0/SE-5 参考。不 commit。
```

---

## Wave1 收口后（主控，不粘给子智能体）

1. 主控逐卡 verify（SE-1 mvn test + 源码自查 + 密钥策略选项呈报用户；SE-2/3/4 设计文档完整性 + grounded + 零源码）。
2. **Gate G1 · SE-0 契约冻结**（主控 + AG-ARCH）：消费 Wave1 设计文档 + SE-5/6/7 接口需求，按 `cards/SE-0-CONTRACT.md` 落 L1 增量（默认零新 WS 事件，走 conversation_message.metadata + 新端点 /clarify /steer + Redis 幂等键 + 双仓映射 + 草稿键形）；ADR **D58** + 索引 §四 登记 SE 系列（份数现采）；P1 回归绿（D52）。
3. G1 出口 → 放行 **Wave2（SE-5 基座）** → G2 真壳 verify → **Wave3（SE-6F/6B/7F/7B 前后端并行）** → G3 共享文件集成 + 联合真壳 E2E → 收口（索引同步 + 主控统一 commit，**需用户显式授权**）。
4. Wave2/Wave3 接管提示词在 G1/G2 后另出（含 SE-0 冻结契约引用 + 扩展点接线规格）。
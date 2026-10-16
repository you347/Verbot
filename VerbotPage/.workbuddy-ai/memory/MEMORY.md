# VerbotPage 项目长期记忆

## 项目结构约定
- **`verbot-web/` 是当前主项目**（外部 agent 应用提供网页介绍 + 网页授权本地登录）：`src/` 为源（index.html / login.html / style.css / app.js / login.js + vendor），`node build.js` 内联 css/js 产出单文件 `dist/verbot.html` + `dist/verbot-login.html`，并改写跨页链接互指；图片素材（landscape.jpg / preview.png / og.png）需手动 `cp src/* dist/`。
- 根目录 `login-register.html` / `login-register-motion.html` / `aurora-landing/` 为历史迭代产物，非当前交付物。
- `preview-card.html`（1440×900）与 `og-card.html`（1200×630）是预览图/社交卡源文件，改风格后需用 `msedge --headless --disable-gpu --screenshot=... --window-size=W,H --virtual-time-budget=5000 file:///...` 重新生成同名 PNG。

## 当前设计系统（2026-10-16 起）：晴空山水风
- 复刻参考视频（Records Labs，`~/Downloads/560.mp4`）的明亮插画风：天空蓝主色 `--brand-500:#2E8BF6`、深海军蓝文字 `#0E2A4D`、浅天底 `#F2F7FE`、暗色主题深夜蓝 `#081426`（主题切换功能保留）。
- Hero：全屏 `landscape.jpg`（吉卜力风山水，视频 0.3s 帧提取）+ veil；`height:100dvh + overflow:clip`； macOS 浏览器产品窗口以负 margin 探出折叠线；标题用 `.hero-title-wrap` + 兄弟节点 `.hl-chip`（橙文件/蓝检索/绿代码，勿放进 h1——会被 splitChars 拆分且被 .line 的 overflow:hidden 裁掉）。
- 全站药丸形按钮（`--r-pill:999px`）：hero 主 CTA 用 `.btn-white`、次 CTA 用 `.btn-peri`，其余区块 `.btn-primary`（蓝天渐变）。
- 深色模式下山水背景自动压暗（filter:brightness）。

## 工程注意点
- 无头 Edge 验证：`--headless`（旧）最小视口宽 500px，测移动端必须加 `--headless=new`；无头 rAF 仅数帧，GSAP 入场动画停在初始态，快照需注入强制终态 CSS（`#pre{display:none}` + `.ch/[data-hero]` opacity/transform 复位）才能看到 final 视觉，真实浏览器无此问题。
- `login.js` / `app.js` 的业务与动画逻辑保持稳定；改版只动 CSS 与结构性 class，JS 依赖的 ID/钩子（#heroTitle、.device、[data-hero]、#lpViews、.lp-tab、.lp-method、form[data-form]、.fld、.lp-send、[data-eye]、[data-asubmit] 等）不可删改。
- Edge 浏览器路径：`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`；本机无 Chrome；8000 端口被占用（WinError 10013），起本地服务用其它端口（曾用 8765）。
- native Windows python 不认 MSYS `/c/...` 路径，python 脚本里用 Windows 路径；ffmpeg 经 `imageio-ffmpeg`（已装入 3.13.12 venv 环境外）获取，截单帧加 `-update 1`。
- Edit 工具匹配失败时优先用 `sed -n | cat -A` 核对不可见字符/颜色值差异，再拆成小段编辑。

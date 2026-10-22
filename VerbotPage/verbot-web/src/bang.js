/* ==========================================================================
   BANG · 宇宙大爆发
   同一套引擎跑两个宿主：
     · mini —— 章节内的常驻星图（#starmap），不需要点击就在动，点光线出详情
     · full —— 全屏爆发浮层，首次进入自动播放一次，之后随时可重看
   光束末端是产品用途 + 好处，文字逐字彩虹；点击后其他光线让位，出详细介绍。
   ========================================================================== */
(function () {
  'use strict';

  var qs = function (s, c) { return (c || document).querySelector(s); };
  var TAU = Math.PI * 2;
  var REDUCE = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ======================================================================
     内容：全部对齐真实实现（工具名 / 状态名 / 阈值 / 交互文案）
     t 标题 · s 一句话好处 · tag 代码级标识 · d 详细介绍 · how 三条怎么用 · to 页内去处
     ====================================================================== */
  var FACTS = [
    {
      t: '多 Agent 并行', s: '一屏看清每个助手的状态与进度', head: 1,
      tag: 'worker:{task_id}',
      d: '每个任务对应一个独立的 Agent 子图，用 thread_namespace 彼此隔离；父任务可以派生子任务，助手之间靠 info_request 与 report_ready 互相通报。谁在跑、卡在哪一步，右栏一眼看完。',
      how: ['右栏「任务追踪 · N Agent」实时列出每个助手',
            '状态只有 空闲 / 执行中 / 等待输入 / 错误 / 已完成 五种',
            '任务支持置顶、重命名，或在独立窗口里打开'],
      to: '#capabilities', toLabel: '看核心能力'
    },
    {
      t: '语音免切屏', s: '说话就是指令，结果自动播报回来', head: 1,
      tag: '/api/v1/voice/asr',
      d: '桌面上有一个可拖动的语音球，按住说话、松开发送，转写结果直接进指令通道；任务完成或出问题时再由 TTS 播报回来。全程不用切窗口，心流不断。',
      how: ['录音按 16kHz 单声道上传，单条 ≤60 秒、≤5MB',
            '识别中 → 提交中 → 播报，状态在球上直接可见',
            '播报按场景分级开关：任务完成、异常告警各管各的'],
      to: '#workflow', toLabel: '看完整工作流'
    },
    {
      t: '本地安全沙箱', s: '调用先过白名单，数据不出设备', head: 1,
      tag: 'SandboxGuard',
      d: '每次工具调用要先过三道闸：路径白名单、网络白名单、频次限制。任何一道不过就直接拦截，通过了才落到沙箱里执行。你的文件和网络动作，都关在自己授权的范围内。',
      how: ['文件只能碰授权工作区与 %TEMP%/verbot/，越界和 ../ 穿越一律拒绝',
            '网络只放 80 / 443，域名白名单为空即全部拒绝，并拒绝 DNS 重绑定',
            '每个 Agent 60 次 / 分钟的工具调用上限，防止失控自旋'],
      to: '#features', toLabel: '看安全设计'
    },
    {
      t: '文件自动整理', s: '按规则重命名归档，桌面不再混乱', head: 1,
      tag: 'file_search · file_read · file_write',
      d: '三个文件工具各司其职：搜索定位、读取理解、写回结果。PDF 支持按页读取，不必把整本塞进上下文；整理完还能顺手写成一份报告，落成可引用的产出。',
      how: ['一句话起手：「读一下工作区里的文件」',
            '大 PDF 按页取，先读薄再总结',
            '产出统一进「产出」页，可用 @ 引用回对话继续处理'],
      to: '#capabilities', toLabel: '看核心能力'
    },
    {
      t: '网页抓取提炼', s: '把资料读薄成摘要，省去复制粘贴',
      tag: 'web_search · web_scrape',
      d: '两个网页工具负责搜和抓：先定位来源，再把正文提炼成你要的粒度。抓取目标必须在域名白名单内，否则宁可失败也不越界。',
      how: ['起手式：「搜索今天的 AI 新闻」「抓取某个网页的内容」',
            '域名不在白名单 = 直接拒绝，不会偷偷发出请求',
            '结果可继续交给别的助手加工，不必重复制贴'],
      to: '#capabilities', toLabel: '看核心能力'
    },
    {
      t: '代码隔离执行', s: '动态生成的代码只在沙箱里跑',
      tag: 'requires_sandbox',
      d: '代码执行和 Shell 命令属于 L2 高危工具：必须带沙箱标记、在断网的容器里运行，并按阶段灰度开启。没开启时，Agent 的工具表里根本看不到它们。',
      how: ['requires_sandbox=true 才允许注册进工具表',
            '与只读工具分开授权，未开启即不可见',
            '执行过程、耗时与结果逐条留痕，可回放'],
      to: '#features', toLabel: '看安全设计'
    },
    {
      t: '系统实时监控', s: 'CPU / 内存 / 进程一句话就能看',
      tag: 'system_monitor',
      d: '一个只读的系统工具，按需采集 CPU、内存、磁盘与进程指标。你问一句，它看一眼，不改任何系统状态，也不需要你亲自打开任务管理器。',
      how: ['metric 可选 cpu / memory / disk / process / all',
            '只读采集，不会写入或终止任何进程',
            '起手式：「看一下当前的资源占用」'],
      to: '#capabilities', toLabel: '看核心能力'
    },
    {
      t: '意图智能路由', s: '自动分派助手，先出计划再执行', head: 1,
      tag: 'plan / goal',
      d: '先做意图分类，再决定走哪条路：plan 模式列出步骤等你确认，goal 模式直接自主完成。确认弹窗会写清一共几步、当前第几步，你随时可以叫停。',
      how: ['「执行步骤 / N 步」逐条可看，确认后才开始动手',
            '提示写得很直白：确认即开始执行；执行中仍可随时停止',
            '输入 /plan 或 /goal 就地切换模式'],
      to: '#workflow', toLabel: '看完整工作流'
    },
    {
      t: '个性化记忆', s: '记住偏好与上下文，越用越懂你', head: 1,
      tag: '四象限记忆',
      d: '记忆板分成「共享 / 私有 × 长期 / 短期」四个格子。共享长期是你自己可维护的全局记忆，私有长期归 Agent；短期记忆自动串联同一 Agent 的上下文，下次开口它已经知道你说到哪了。',
      how: ['全局分类：偏好 / 个人信息 / 习惯 / 特殊记忆',
            '条目带 private / explicit / workspace / public 作用域',
            '字段级读取裁剪，越权的字段直接不返回'],
      to: '#features', toLabel: '看记忆机制'
    },
    {
      t: '毫秒级响应', s: '指令 500ms 内落地，说话即调度',
      tag: 'ws://…/ws/agent_status',
      d: '本地双通道：接口走 :8080，状态与语音走 :8000 的 WebSocket 实时推送，不靠轮询。断线按指数退避重连，恢复后一次性把全部助手状态拉回来。',
      how: ['底部状态栏常驻显示 API 延迟与实时通道是否已连接',
            '重连退避 1s→2s→4s→8s→16s→30s，最多 10 次',
            '重连成功后全量刷新，不会出现半截状态'],
      to: '#stats', toLabel: '看性能数据'
    },
    {
      t: '工作区白名单', s: '越界即拦截，授权范围内才放行',
      tag: 'workspace_path',
      d: '每个 Agent 绑定一个工作区路径，所有文件动作只能在里面发生。没设工作区时它只能陪你聊，不能替你动手——这条边界是产品行为，不是提示词。',
      how: ['任务条直接显示工作区路径，或明确写着「未设置工作区」',
            '输入 /workspace 就地切换，不必重开任务',
            '工具卡固定标注：路径白名单校验 · 工作区内读写'],
      to: '#features', toLabel: '看安全设计'
    },
    {
      t: '多用户隔离', s: '团队各自独立，可审计可追溯',
      tag: 'user_id + JWT',
      d: '数据按 user_id 分区，鉴权走 JWT；对话日志、任务快照、系统日志全程留痕。每一步都能回溯到具体的人、哪个 Agent、哪个任务。',
      how: ['任务状态机：created→planning→executing→done，含 waiting_input / retrying / cancelled',
            '通知分 ERR / DONE / WAIT / INFO 四类，只推你该看的',
            '产出可回溯到来源 Agent 与任务编号'],
      to: '#scenes', toLabel: '看使用场景'
    }
  ];

  var HEAD = [];
  FACTS.forEach(function (f, i) { if (f.head) HEAD.push({ f: f, i: i }); });

  var GAP = 15;      /* 光线末端与文字的间距 */
  var SEGS = 26;     /* 曲线采样段数 */

  /* ======================================================================
     声音（跟随导航栏的音效开关）
     ====================================================================== */
  var actx = null;
  function soundOn() {
    var b = qs('#soundBtn');
    return !!(b && b.classList.contains('on'));
  }
  function ac() {
    if (!actx) actx = new (window.AudioContext || window.webkitAudioContext)();
    if (actx.state === 'suspended') actx.resume();
    return actx;
  }
  function boom() {
    if (!soundOn()) return;
    try {
      var a = ac(), t = a.currentTime;
      var o = a.createOscillator(), g = a.createGain();
      o.type = 'sine';
      o.frequency.setValueAtTime(170, t);
      o.frequency.exponentialRampToValueAtTime(36, t + 0.95);
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.2, t + 0.035);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 1.15);
      o.connect(g); g.connect(a.destination); o.start(t); o.stop(t + 1.2);

      var n = Math.floor(a.sampleRate * 1.1);
      var buf = a.createBuffer(1, n, a.sampleRate), d = buf.getChannelData(0);
      for (var i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / n, 2.1);
      var src = a.createBufferSource(); src.buffer = buf;
      var bp = a.createBiquadFilter(); bp.type = 'bandpass'; bp.Q.value = 0.7;
      bp.frequency.setValueAtTime(380, t);
      bp.frequency.exponentialRampToValueAtTime(3400, t + 0.75);
      var g2 = a.createGain();
      g2.gain.setValueAtTime(0.0001, t);
      g2.gain.exponentialRampToValueAtTime(0.075, t + 0.06);
      g2.gain.exponentialRampToValueAtTime(0.0001, t + 1.1);
      src.connect(bp); bp.connect(g2); g2.connect(a.destination); src.start(t);
    } catch (e) { /* 无声也能看 */ }
  }
  function chime(k, total, gain) {
    if (!soundOn()) return;
    try {
      var a = ac(), t = a.currentTime;
      var f = 520 * Math.pow(2, (k / Math.max(1, total)) * 0.9);
      var o = a.createOscillator(), g = a.createGain();
      o.type = 'triangle'; o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(gain || 0.014, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.34);
      o.connect(g); g.connect(a.destination); o.start(t); o.stop(t + 0.36);
    } catch (e) { /* noop */ }
  }
  /* 点开详情时的一声轻响 */
  function tick(h) {
    if (!soundOn()) return;
    try {
      var a = ac(), t = a.currentTime;
      var o = a.createOscillator(), g = a.createGain();
      o.type = 'sine';
      o.frequency.value = 660 * Math.pow(2, ((h || 0) % 12) / 12);
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.02, t + 0.012);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.26);
      o.connect(g); g.connect(a.destination); o.start(t); o.stop(t + 0.28);
    } catch (e) { /* noop */ }
  }

  /* ======================================================================
     DOM 小工具
     ====================================================================== */
  function h(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }
  function svg(path, w) {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('fill', 'none');
    s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', w || '2.4');
    s.setAttribute('stroke-linecap', 'round');
    s.setAttribute('stroke-linejoin', 'round');
    s.innerHTML = path;
    return s;
  }
  function pad2(n) { return (n < 10 ? '0' : '') + n; }

  /* 逐字彩虹 */
  function rainbow(box, text, base, step) {
    box.textContent = '';
    Array.prototype.forEach.call(text, function (c, k) {
      var s = h('i', null, c === ' ' ? '\u00A0' : c);
      s.style.setProperty('--ci', k);
      s.style.setProperty('--h', (base + k * (step || 24)) % 360);
      box.appendChild(s);
    });
  }

  /* ======================================================================
     详情面板（mini 与 full 共用同一份渲染）
     ====================================================================== */
  function fillDetail(box, i, hue) {
    var f = FACTS[i];
    var total = FACTS.length;
    var base = hue || 0;
    box.textContent = '';

    var top = h('div', 'dt-top');
    top.appendChild(h('span', 'dt-idx', pad2(i + 1) + ' / ' + pad2(total)));
    top.appendChild(h('span', 'dt-tag', f.tag));
    box.appendChild(top);

    var t = h('h3', 'dt-title');
    rainbow(t, f.t, base, 26);
    box.appendChild(t);

    box.appendChild(h('p', 'dt-lead', f.d));

    var ul = h('ul', 'dt-how');
    f.how.forEach(function (line) {
      var li = h('li');
      li.appendChild(svg('<path d="M20 6 9 17l-5-5"/>', '2.8'));
      li.appendChild(h('span', null, line));
      ul.appendChild(li);
    });
    box.appendChild(ul);

    var foot = h('div', 'dt-foot');
    var a = h('a', 'dt-link');
    a.setAttribute('href', f.to);
    a.appendChild(h('span', null, f.toLabel));
    a.appendChild(svg('<path d="M5 12h14M13 6l6 6-6 6"/>'));
    foot.appendChild(a);
    var x = h('button', 'dt-close');
    x.type = 'button';
    x.setAttribute('aria-label', '收起详情');
    x.appendChild(svg('<path d="M18 6 6 18M6 6l12 12"/>'));
    foot.appendChild(x);
    box.appendChild(foot);
  }

  /* 常驻星图的初始引导态：还没人点的时候不留白 */
  function fillGuide(box, list) {
    box.textContent = '';
    var top = h('div', 'dt-top');
    top.appendChild(h('span', 'dt-idx', '能力星图'));
    top.appendChild(h('span', 'dt-tag', '点一条光线试试'));
    box.appendChild(top);

    var t = h('h3', 'dt-title');
    rainbow(t, '每一条光线，都是一件能交给它的事', 200, 18);
    box.appendChild(t);

    box.appendChild(h('p', 'dt-lead',
      '中间的亮点就是 Verbot 本身。光线伸到哪里，哪件事就在你的桌面上发生——点开任意一条，看它具体怎么做。'));

    var wrapEl = h('div', 'dt-chips');
    list.forEach(function (x) {
      var b = h('button', 'dt-chip', FACTS[x.i].t);
      b.type = 'button';
      b.dataset.pick = x.i;
      b.style.setProperty('--h', Math.round((x.n / list.length) * 330 + 4));
      wrapEl.appendChild(b);
    });
    box.appendChild(wrapEl);
  }

  /* ======================================================================
     引擎
     ====================================================================== */
  function makeEngine(cfg) {
    var root = cfg.root, cv = cfg.cv, labelBox = cfg.labels;
    if (!root || !cv || !cv.getContext) return null;
    var ctx = cv.getContext('2d');
    var CHARGE = cfg.charge, SEQ = cfg.seq, MODAL = !!cfg.modal;
    var facts = cfg.facts;
    var detailBox = cfg.detail || null;

    var W = 0, H = 0, DPR = 1, cx = 0, cy = 0, pad = {};
    var labels = [], rays = [], fils = [], sparks = [], waves = [], stars = [], nebs = [];
    var live = false, raf = 0, t0 = 0, tLast = 0, tNow = 0, lit = 0, boomAt = -1;
    var sel = -1, lastTrigger = null;
    var reflow = -1;

    /* ---- 尺寸 ---- */
    function computePad() {
      var tight = W < 760;
      var p = cfg.padFn
        ? cfg.padFn(W, H, tight)
        : { x: tight ? 10 : 26, t: tight ? 112 : 128, b: tight ? 96 : 108 };
      /* 允许左右不等宽：详情卡贴在某一侧时只让出那一侧 */
      pad = {
        l: p.l != null ? p.l : p.x,
        r: p.r != null ? p.r : p.x,
        t: p.t, b: p.b
      };
    }
    /* 爆发点取「空闲区」的中心，不是画布中心 */
    function center() {
      cx = pad.l + (W - pad.l - pad.r) / 2;
      cy = Math.round(pad.t + (H - pad.t - pad.b) * (cfg.cyRatio || 0.47));
    }
    function resize() {
      DPR = Math.min(2, window.devicePixelRatio || 1);
      W = root.clientWidth || 1;
      H = root.clientHeight || 1;
      cv.width = Math.round(W * DPR);
      cv.height = Math.round(H * DPR);
      ctx.setTransform(DPR, 0, 0, DPR, 0, 0);

      computePad();
      center();

      stars = [];
      var sn = Math.round((W * H) / (cfg.starDensity || 9000));
      for (var i = 0; i < sn; i++) {
        stars.push({
          x: Math.random() * W, y: Math.random() * H,
          r: Math.random() < 0.86 ? 1 : 2,
          a: 0.22 + Math.random() * 0.6,
          sp: 0.5 + Math.random() * 1.8, ph: Math.random() * TAU
        });
      }
      nebs = [];
      var nh = [212, 268, 190, 330, 148, 24];
      for (var j = 0; j < 6; j++) {
        nebs.push({
          x: Math.random() * W, y: Math.random() * H,
          r: Math.min(W, H) * (0.24 + Math.random() * 0.3),
          h: nh[j], a: 0.05 + Math.random() * 0.045,
          sp: 0.12 + Math.random() * 0.2, ph: Math.random() * TAU
        });
      }
    }

    /* ---- 标签 ---- */
    function buildLabels(n) {
      labelBox.textContent = '';
      labels = [];
      for (var i = 0; i < n; i++) {
        var fi = facts[i].idx;
        var f = FACTS[fi];
        var el = h('button', 'bang-lb');
        el.type = 'button';
        el.dataset.i = fi;
        el.setAttribute('aria-expanded', 'false');
        var inn = h('div', 'lb-in');
        var b = h('b');
        rainbow(b, f.t, Math.round((i / n) * 330 + 4));
        inn.appendChild(b);
        inn.appendChild(h('small', null, f.s));
        el.appendChild(inn);
        el.style.setProperty('--h', Math.round((i / n) * 330 + 4));
        el.addEventListener('click', function (e) {
          e.preventDefault();
          e.stopPropagation();
          pick(parseInt(this.dataset.i, 10));
        });
        labelBox.appendChild(el);
        labels.push({
          el: el, fi: fi, w: 0, h: 0, x: 0, y: 0, len: 0, ang: 0, side: 'right',
          jit: (Math.random() * 2 - 1) * 0.13,
          rnd: Math.random(), shown: false
        });
      }
    }

    /* 锚点在安全区内还能走的区间（前提：文字框不出界） */
    function span(L) {
      var right = L.side !== 'left';
      return {
        x0: right ? pad.l - GAP : pad.l + L.w + GAP,
        x1: right ? W - pad.r - L.w - GAP : W - pad.r + GAP,
        y0: pad.t + L.h / 2,
        y1: H - pad.b - L.h / 2
      };
    }

    function clipTo(L, g) {
      if (g.x1 < g.x0) L.x = (g.x0 + g.x1) / 2;
      else L.x = Math.max(g.x0, Math.min(L.x, g.x1));
      L.y = Math.max(g.y0, Math.min(L.y, g.y1));
    }

    /* 同一侧竖向排队：只把真挤在一起的往下让，其余保持星图该有的散落感。
       成对互推解决不了「两边都贴着边界」，排队是这一列的兜底 */
    function stackSide(side) {
      var list = [], k;
      for (k = 0; k < labels.length; k++) if (labels[k].side === side) list.push(labels[k]);
      if (list.length < 2) return;
      list.sort(function (a, b) { return a.y - b.y; });
      var lo = pad.t, hi = H - pad.b, air = 9;
      for (var it = 0; it < 4; it++) {
        for (k = 1; k < list.length; k++) {
          var need = list[k - 1].y + (list[k - 1].h + list[k].h) / 2 + air;
          if (list[k].y < need) list[k].y = need;
        }
        var over = list[list.length - 1].y + list[list.length - 1].h / 2 - hi;
        if (over <= 0) return;
        var head = list[0].y - list[0].h / 2 - lo;
        if (head >= over) {
          for (k = 0; k < list.length; k++) list[k].y -= over;
          return;
        }
        /* 上下都顶死了：整侧均匀摊开 */
        var step = (hi - lo - list[0].h / 2 - list[list.length - 1].h / 2) / (list.length - 1);
        for (k = 0; k < list.length; k++) list[k].y = lo + list[0].h / 2 + k * step;
      }
    }

    /* 沿某方向，标签整体还能走多远 */
    function fit(ang, w, hh) {
      var dx = Math.cos(ang), dy = Math.sin(ang);
      var ex = GAP + w + 10, ey = hh / 2 + 10;
      var t = 1e9;
      if (dx > 0.06) t = Math.min(t, (W - pad.r - ex - cx) / dx);
      else if (dx < -0.06) t = Math.min(t, (cx - pad.l - ex) / -dx);
      if (dy > 0.06) t = Math.min(t, (H - pad.b - ey - cy) / dy);
      else if (dy < -0.06) t = Math.min(t, (cy - pad.t - ey) / -dy);
      return Math.max(72, Math.min(t, 1e8));
    }

    /* 由锚点反推文字框、方向与光线几何（重排动画每帧都要跑一遍） */
    function place(i) {
      var L = labels[i], r = rays[i];
      L.side = L.x >= cx ? 'right' : 'left';

      var bx = L.side === 'right' ? L.x + GAP : L.x - GAP - L.w;
      var by = L.y - L.h / 2;
      if (L.w > W - pad.l - pad.r) bx = pad.l + (W - pad.l - pad.r - L.w) / 2;
      bx = Math.max(pad.l, Math.min(bx, W - pad.r - L.w));
      by = Math.max(pad.t, Math.min(by, H - pad.b - L.h));

      var ax = L.side === 'right' ? bx - GAP : bx + L.w + GAP;
      var ay = by + L.h / 2;
      var dx = ax - cx, dy = ay - cy;
      L.len = Math.max(60, Math.hypot(dx, dy));
      L.ang = Math.atan2(dy, dx);
      L.x = ax; L.y = ay;
      var ux = dx / L.len, uy = dy / L.len;

      L.el.dataset.side = L.side;
      L.el.style.left = (L.side === 'right' ? bx : bx + L.w) + 'px';
      L.el.style.top = ay + 'px';
      L.el.style.setProperty('--ux', ux.toFixed(3));
      L.el.style.setProperty('--uy', uy.toFixed(3));

      var bow = L.len * (0.1 + L.rnd * 0.16) * (i % 2 ? 1 : -1);
      r.c1x = cx + dx * 0.5 - uy * bow;
      r.c1y = cy + dy * 0.5 + ux * bow;
      r.ex = ax; r.ey = ay; r.len = L.len;
    }

    function layout(keep) {
      var want = cfg.countFn ? cfg.countFn(W, H) : facts.length;
      if (labels.length !== want) buildLabels(want);
      var n = labels.length, i, L;

      for (i = 0; i < n; i++) {
        L = labels[i];
        L.w = L.el.offsetWidth || 160;
        L.h = L.el.offsetHeight || 44;
        L.ang = -Math.PI / 2 + (i / n) * TAU + L.jit;
        L.side = Math.cos(L.ang) >= 0 ? 'right' : 'left';
        var reach = fit(L.ang, L.w, L.h);
        var f = (i % 2 ? 0.6 : 0.93) * (0.9 + L.rnd * 0.18);
        L.len = Math.max(78, reach * f);
        L.x = cx + Math.cos(L.ang) * L.len;
        L.y = cy + Math.sin(L.ang) * L.len;
      }

      /* 推开互相压住的标签：往还推得动的方向推，推完立刻收进安全区，
         免得贴着边界的那一步被 place() 拽回来白挤一场 */
      for (var pass = 0; pass < 40; pass++) {
        var moved = false;
        for (i = 0; i < n; i++) {
          for (var j = i + 1; j < n; j++) {
            var A = labels[i], B = labels[j];
            var aw = A.w + GAP * 2 + 12, ah = A.h + 14;
            var bw = B.w + GAP * 2 + 12, bh = B.h + 14;
            var sa = A.side === 'left' ? -1 : 1, sb = B.side === 'left' ? -1 : 1;
            var ax = A.x + sa * aw / 2, bx0 = B.x + sb * bw / 2;
            var ox = (aw + bw) / 2 - Math.abs(ax - bx0);
            var oy = (ah + bh) / 2 - Math.abs(A.y - B.y);
            if (ox <= 0 || oy <= 0) continue;
            moved = true;
            var ga = span(A), gb = span(B);
            var hd = ax <= bx0 ? -1 : 1, vd = A.y <= B.y ? -1 : 1;
            var roomH = (hd < 0 ? A.x - ga.x0 : ga.x1 - A.x) + (hd > 0 ? B.x - gb.x0 : gb.x1 - B.x);
            var roomV = (vd < 0 ? A.y - ga.y0 : ga.y1 - A.y) + (vd > 0 ? B.y - gb.y0 : gb.y1 - B.y);
            /* 两个方向都让得开，就挑开销占比更小的那个方向 */
            var okH = roomH > ox * 1.1, okV = roomV > oy * 1.1;
            if (okV && (!okH || oy / Math.max(roomV, 1) < ox / Math.max(roomH, 1))) {
              var vp = Math.min(oy * 0.34, 28);
              A.y += vd * vp; B.y -= vd * vp;
            } else {
              var hp = Math.min(ox * 0.32, 22);
              A.x += hd * hp; B.x -= hd * hp;
            }
            clipTo(A, ga); clipTo(B, gb);
          }
        }
        if (!moved) break;
      }

      /* 互推收敛不了就分侧排队，排完再收一次安全区 */
      for (i = 0; i < n; i++) labels[i].side = labels[i].x >= cx ? 'right' : 'left';
      stackSide('left');
      stackSide('right');
      for (i = 0; i < n; i++) clipTo(labels[i], span(labels[i]));

      /* 文字框收进安全区 → 反推光线终点 → 曲线控制点 */
      rays.length = n;
      for (i = 0; i < n; i++) {
        L = labels[i];
        if (!rays[i]) rays[i] = { w: 1.5 + L.rnd * 1.1, ph: L.rnd * TAU, start: 0, dur: 1, shown: false, p: 0 };
        rays[i].hue = Math.round((i / n) * 330 + 4);
        place(i);
        L.tx = L.x; L.ty = L.y;
        L.x = L.px || L.tx; L.y = L.py || L.ty;
        place(i);
        L.shown = false;
      }

      /* 重排：逐帧滑到新位置，光线跟着一起长回去，不留一根指向空气的线 */
      var slide = keep && !REDUCE;
      for (i = 0; i < n; i++) {
        if (!slide) {
          labels[i].x = labels[i].tx; labels[i].y = labels[i].ty;
          labels[i].px = labels[i].tx; labels[i].py = labels[i].ty;
          place(i);
        }
      }
      reflow = slide ? 0 : -1;

      /* 随机先后顺序，爆开时更有层次 */
      var order = labels.map(function (_, i) { return i; });
      for (i = order.length - 1; i > 0; i--) {
        var k = Math.floor(Math.random() * (i + 1));
        var tmp = order[i]; order[i] = order[k]; order[k] = tmp;
      }
      order.forEach(function (idx, k) {
        rays[idx].start = CHARGE + 0.03 + k * (cfg.stagger || 0.055);
        rays[idx].dur = (SEQ ? 0.86 : 0.5) + labels[idx].rnd * (SEQ ? 0.5 : 0.3);
      });

      if (keep) settle();
      if (cfg.count) cfg.count.textContent = '已点亮 ' + pad2(lit) + ' / ' + pad2(labels.length);
    }

    /* 直接落到完成态（重排 / 减少动态效果时复用） */
    function settle() {
      rays.forEach(function (r) { r.start = -10; r.dur = 1; r.p = 1; r.shown = true; });
      labels.forEach(function (L) { L.shown = true; L.el.classList.add('in'); });
      lit = labels.length;
      if (cfg.count) cfg.count.textContent = '已点亮 ' + pad2(lit) + ' / ' + pad2(lit);
    }

    function qpt(ax, ay, cxp, cyp, bx, by, u) {
      var m = 1 - u;
      return {
        x: m * m * ax + 2 * m * u * cxp + u * u * bx,
        y: m * m * ay + 2 * m * u * cyp + u * u * by
      };
    }
    function pt(r, u) { return qpt(cx, cy, r.c1x, r.c1y, r.ex, r.ey, u); }

    /* ---- 粒子 ---- */
    function spawnFils(count, life, spread, alpha) {
      if (fils.length > (cfg.filCap || 240)) return;
      for (var i = 0; i < count; i++) {
        var a = Math.random() * TAU;
        var len = Math.min(W, H) * (0.16 + Math.random() * 0.72) * spread;
        fils.push({
          a: a, len: len, bow: (Math.random() * 2 - 1) * len * 0.26,
          h: (Math.random() * 360) | 0, w: 0.4 + Math.random() * 1.4,
          born: tNow, life: life * (0.55 + Math.random() * 0.9),
          sp: 0.75 + Math.random() * 1.1, a0: alpha
        });
      }
    }
    function spark(x, y, vx, vy, life, hh, r) {
      if (sparks.length > (cfg.sparkCap || 560)) return;
      sparks.push({ x: x, y: y, px: x, py: y, vx: vx, vy: vy, age: 0, life: life, h: hh, r: r });
    }
    function burst(t) {
      for (var i = 0; i < 190; i++) {
        var a = Math.random() * TAU;
        var sp = 180 + Math.random() * 820;
        spark(cx, cy, Math.cos(a) * sp, Math.sin(a) * sp,
          0.55 + Math.random() * 1.25, (Math.random() * 360) | 0, 0.7 + Math.random() * 1.5);
      }
      spawnFils(96, 1.5, 1, 0.85);
      for (var k = 0; k < 4; k++) {
        waves.push({
          born: t + k * 0.13, h: (k * 74 + 190) % 360,
          w: 2.6 - k * 0.45, dur: 1.5 + k * 0.42,
          max: Math.hypot(W, H) * (0.5 + k * 0.16)
        });
      }
      if (cfg.flash) {
        cfg.flash.classList.remove('go');
        void cfg.flash.offsetWidth;
        cfg.flash.classList.add('go');
      }
      boom();
    }

    /* ---- 绘制 ---- */
    function glow(x, y, r, hh, a) {
      if (r <= 0 || a <= 0.002) return;
      var g = ctx.createRadialGradient(x, y, 0, x, y, r);
      g.addColorStop(0, 'hsla(' + hh + ',100%,72%,' + a.toFixed(3) + ')');
      g.addColorStop(0.42, 'hsla(' + hh + ',100%,60%,' + (a * 0.34).toFixed(3) + ')');
      g.addColorStop(1, 'hsla(' + hh + ',100%,55%,0)');
      ctx.fillStyle = g;
      ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.fill();
    }
    function curve(ax, ay, cxp, cyp, bx, by, u) {
      var steps = Math.max(2, Math.round(SEGS * u));
      ctx.beginPath();
      ctx.moveTo(ax, ay);
      for (var i = 1; i <= steps; i++) {
        var t = (i / steps) * u, m = 1 - t;
        ctx.lineTo(m * m * ax + 2 * m * t * cxp + t * t * bx,
                   m * m * ay + 2 * m * t * cyp + t * t * by);
      }
    }
    function drawSpace(t) {
      var g = ctx.createRadialGradient(cx, cy, 0, cx, cy, Math.max(W, H) * 0.8);
      g.addColorStop(0, 'rgba(24,52,102,.5)');
      g.addColorStop(0.42, 'rgba(9,19,42,.3)');
      g.addColorStop(1, 'rgba(2,5,14,0)');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, W, H);

      for (var i = 0; i < nebs.length; i++) {
        var n = nebs[i];
        var nx = n.x + Math.sin(t * n.sp + n.ph) * 30;
        var ny = n.y + Math.cos(t * n.sp * 0.8 + n.ph) * 24;
        var r = n.r * (1 + Math.sin(t * 0.32 + n.ph) * 0.07);
        var ng = ctx.createRadialGradient(nx, ny, 0, nx, ny, r);
        var a = n.a * (0.7 + 0.3 * Math.sin(t * 0.55 + n.ph));
        ng.addColorStop(0, 'hsla(' + n.h + ',92%,64%,' + a.toFixed(3) + ')');
        ng.addColorStop(1, 'hsla(' + n.h + ',92%,64%,0)');
        ctx.fillStyle = ng;
        ctx.beginPath(); ctx.arc(nx, ny, r, 0, TAU); ctx.fill();
      }
      for (i = 0; i < stars.length; i++) {
        var s = stars[i];
        var al = s.a * (0.4 + 0.6 * Math.abs(Math.sin(t * s.sp + s.ph)));
        ctx.fillStyle = 'rgba(224,240,255,' + al.toFixed(3) + ')';
        ctx.fillRect(s.x, s.y, s.r, s.r);
      }
    }
    function drawWaves(t) {
      for (var i = waves.length - 1; i >= 0; i--) {
        var w = waves[i];
        var p = (t - w.born) / w.dur;
        if (p < 0) continue;
        if (p >= 1) { waves.splice(i, 1); continue; }
        var e = 1 - Math.pow(1 - p, 3);
        var r = e * w.max;
        var a = Math.pow(1 - p, 2.1) * 0.5;
        ctx.strokeStyle = 'hsla(' + w.h + ',100%,74%,' + a.toFixed(3) + ')';
        ctx.lineWidth = w.w * (1 - p * 0.6);
        ctx.beginPath(); ctx.arc(cx, cy, r, 0, TAU); ctx.stroke();
        ctx.strokeStyle = 'hsla(' + w.h + ',100%,92%,' + (a * 0.5).toFixed(3) + ')';
        ctx.lineWidth = 0.8;
        ctx.beginPath(); ctx.arc(cx, cy, r * 0.985, 0, TAU); ctx.stroke();
      }
    }
    function drawFils(t) {
      for (var i = fils.length - 1; i >= 0; i--) {
        var f = fils[i];
        var p = (t - f.born) / f.life;
        if (p >= 1 || p < 0) { if (p >= 1) fils.splice(i, 1); continue; }
        var head = Math.min(1, p * f.sp * 1.7);
        var a = Math.pow(1 - p, 1.5) * f.a0;
        var dx = Math.cos(f.a), dy = Math.sin(f.a);
        var ex = cx + dx * f.len, ey = cy + dy * f.len;
        var c1x = cx + dx * f.len * 0.5 - dy * f.bow;
        var c1y = cy + dy * f.len * 0.5 + dx * f.bow;
        ctx.strokeStyle = 'hsla(' + f.h + ',100%,70%,' + (a * 0.55).toFixed(3) + ')';
        ctx.lineWidth = f.w;
        curve(cx, cy, c1x, c1y, ex, ey, head);
        ctx.stroke();
        if (head < 1) {
          var hp = qpt(cx, cy, c1x, c1y, ex, ey, head);
          glow(hp.x, hp.y, 7 * a + 2, f.h, a * 0.75);
        }
      }
    }
    function drawRays(t) {
      for (var i = 0; i < rays.length; i++) {
        var r = rays[i];
        var p = (t - r.start) / r.dur;
        if (p <= 0) continue;
        p = Math.min(1, p);
        r.p = p;
        /* 光线先延伸：后段减速，冲出去的感觉 */
        var u = 1 - Math.pow(1 - p, 4);
        var done = p >= 1;
        var breath = done ? 0.74 + 0.26 * Math.sin(t * 1.5 + r.ph) : 1;
        /* 选中一条时，其余让位 */
        var dim = sel < 0 ? 1 : (labels[i] && labels[i].fi === sel ? 1.35 : 0.16);
        if (dim > 1) breath = 1;
        var k = Math.min(1, dim);

        ctx.strokeStyle = 'hsla(' + r.hue + ',100%,62%,' + (0.1 * breath * k).toFixed(3) + ')';
        ctx.lineWidth = r.w * 5.5;
        curve(cx, cy, r.c1x, r.c1y, r.ex, r.ey, u); ctx.stroke();

        ctx.strokeStyle = 'hsla(' + r.hue + ',100%,68%,' + (0.3 * breath * k).toFixed(3) + ')';
        ctx.lineWidth = r.w * 1.9;
        curve(cx, cy, r.c1x, r.c1y, r.ex, r.ey, u); ctx.stroke();

        ctx.strokeStyle = 'hsla(' + r.hue + ',100%,92%,' + (0.92 * breath * Math.min(1, dim)).toFixed(3) + ')';
        ctx.lineWidth = Math.max(0.7, r.w * 0.62 * (dim > 1 ? 1.7 : 1));
        curve(cx, cy, r.c1x, r.c1y, r.ex, r.ey, u); ctx.stroke();

        if (!done) {
          var head = pt(r, u);
          glow(head.x, head.y, 20, r.hue, 0.5);
          glow(head.x, head.y, 6, r.hue, 0.95);
          if (Math.random() < 0.85) {
            var a = Math.atan2(head.y - cy, head.x - cx);
            spark(head.x, head.y,
              Math.cos(a) * (30 + Math.random() * 90) + (Math.random() * 2 - 1) * 46,
              Math.sin(a) * (30 + Math.random() * 90) + (Math.random() * 2 - 1) * 46,
              0.4 + Math.random() * 0.7, r.hue, 0.6 + Math.random() * 1.1);
          }
        } else {
          glow(r.ex, r.ey, 9 + Math.sin(t * 2.4 + r.ph) * 2, r.hue, 0.55 * breath * k);
          ctx.fillStyle = 'hsla(' + r.hue + ',100%,94%,' + (0.9 * Math.min(1, dim)).toFixed(3) + ')';
          ctx.beginPath(); ctx.arc(r.ex, r.ey, 2.1, 0, TAU); ctx.fill();
          var q = (t * 0.22 + r.ph / TAU) % 1;
          var pp = pt(r, q);
          glow(pp.x, pp.y, 11, r.hue, 0.34 * breath * k);
          /* 选中的节点：一圈确认环 */
          if (dim > 1) {
            ctx.strokeStyle = 'hsla(' + r.hue + ',100%,80%,.7)';
            ctx.lineWidth = 1.4;
            ctx.beginPath();
            ctx.arc(r.ex, r.ey, 11 + Math.sin(t * 3) * 2.4, 0, TAU);
            ctx.stroke();
          }
        }
      }
    }
    function drawSparks(dt) {
      for (var i = sparks.length - 1; i >= 0; i--) {
        var s = sparks[i];
        s.age += dt;
        if (s.age >= s.life) { sparks.splice(i, 1); continue; }
        s.px = s.x; s.py = s.y;
        s.x += s.vx * dt; s.y += s.vy * dt;
        s.vx *= 0.972; s.vy *= 0.972;
        var kk = 1 - s.age / s.life;
        ctx.strokeStyle = 'hsla(' + s.h + ',100%,78%,' + (kk * 0.85).toFixed(3) + ')';
        ctx.lineWidth = s.r * kk + 0.25;
        ctx.beginPath(); ctx.moveTo(s.px, s.py); ctx.lineTo(s.x, s.y); ctx.stroke();
      }
    }
    function drawCore(t) {
      var charging = SEQ && t < CHARGE;
      var p = charging ? t / CHARGE : 1;
      var after = t - CHARGE;
      var a, r;
      if (charging) {
        a = 0.3 + p * 0.7;
        r = 2.5 + p * 11;
        var ring = 190 * (1 - p) + r;
        ctx.strokeStyle = 'rgba(190,226,255,' + (0.1 + p * 0.3).toFixed(3) + ')';
        ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.arc(cx, cy, ring, 0, TAU); ctx.stroke();
        ctx.strokeStyle = 'rgba(140,200,255,' + (0.06 + p * 0.2).toFixed(3) + ')';
        ctx.beginPath(); ctx.arc(cx, cy, ring * 0.62, 0, TAU); ctx.stroke();
        if (Math.random() < 0.9) {
          var ang = Math.random() * TAU;
          var rad = 130 + Math.random() * 190;
          var life = 0.3 + Math.random() * 0.3;
          spark(cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad,
            -Math.cos(ang) * rad / life, -Math.sin(ang) * rad / life,
            life, (Math.random() * 360) | 0, 0.8 + Math.random());
        }
      } else {
        a = SEQ ? Math.max(0.42, 1 - after * 0.3) : 0.72 + 0.14 * Math.sin(t * 1.1);
        r = (SEQ ? 12 : 8) + Math.sin(t * 2.1) * 2.6;
      }
      glow(cx, cy, r * 9, 208, a * 0.34);
      glow(cx, cy, r * 3.2, 200, a * 0.6);
      ctx.fillStyle = 'rgba(255,255,255,' + a.toFixed(3) + ')';
      ctx.beginPath(); ctx.arc(cx, cy, r * 0.55, 0, TAU); ctx.fill();

      var rot = t * 0.16, L = r * (charging ? 5 + p * 7 : 9);
      for (var i = 0; i < 4; i++) {
        var an = rot + i * Math.PI / 2;
        var g = ctx.createLinearGradient(cx, cy, cx + Math.cos(an) * L, cy + Math.sin(an) * L);
        g.addColorStop(0, 'rgba(226,242,255,' + (a * 0.5).toFixed(3) + ')');
        g.addColorStop(1, 'rgba(226,242,255,0)');
        ctx.strokeStyle = g;
        ctx.lineWidth = i % 2 ? 1.1 : 2.2;
        ctx.beginPath();
        ctx.moveTo(cx - Math.cos(an) * L * 0.5, cy - Math.sin(an) * L * 0.5);
        ctx.lineTo(cx + Math.cos(an) * L, cy + Math.sin(an) * L);
        ctx.stroke();
      }
    }
    function shake(t) {
      if (!SEQ) return;
      var d = t - CHARGE;
      if (d < 0 || d > 0.75) { if (root.style.transform) root.style.transform = ''; return; }
      var kk = Math.pow(1 - d / 0.75, 2) * 7;
      root.style.transform = 'translate3d(' + ((Math.random() * 2 - 1) * kk).toFixed(2) + 'px,' +
        ((Math.random() * 2 - 1) * kk).toFixed(2) + 'px,0)';
    }

    /* ---- 循环 ---- */
    function stepReflow(dt) {
      if (reflow < 0) return;
      reflow = Math.min(1, reflow + dt / 0.62);
      var e = 1 - Math.pow(1 - reflow, 3);
      for (var i = 0; i < labels.length; i++) {
        var L = labels[i];
        L.x = L.px + (L.tx - L.px) * e;
        L.y = L.py + (L.ty - L.py) * e;
        place(i);
      }
      if (reflow >= 1) {
        reflow = -1;
        for (i = 0; i < labels.length; i++) {
          labels[i].px = labels[i].tx; labels[i].py = labels[i].ty;
        }
      }
    }

    function frame(ts) {
      if (!live) return;
      var dt = Math.min(0.05, (ts - tLast) / 1000) || 0.016;
      tLast = ts;
      tNow = (ts - t0) / 1000;
      var t = tNow;
      stepReflow(dt);

      if (boomAt < 0 && SEQ && t >= CHARGE) { boomAt = t; burst(t); }

      if ((!SEQ || t > CHARGE + 0.5) && fils.length < (SEQ ? 70 : 34) && Math.random() < (SEQ ? 0.34 : 0.14)) {
        spawnFils(2, 3.4, 0.9, SEQ ? 0.3 : 0.2);
      }

      ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
      ctx.clearRect(0, 0, W, H);
      ctx.globalCompositeOperation = 'lighter';
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      drawSpace(t);
      drawWaves(t);
      drawFils(t);
      drawRays(t);
      drawSparks(dt);
      drawCore(t);
      ctx.globalCompositeOperation = 'source-over';
      shake(t);

      for (var i = 0; i < rays.length; i++) {
        var r = rays[i], L = labels[i];
        if (!r.shown && r.p >= 0.93) {
          r.shown = true;
          L.shown = true;
          L.el.classList.add('in');
          lit++;
          if (cfg.count) {
            cfg.count.textContent = '已点亮 ' + pad2(lit) + ' / ' + pad2(labels.length);
          }
          if (SEQ) chime(lit, labels.length);
        }
      }
      raf = requestAnimationFrame(frame);
    }

    function start() {
      if (live) return;
      live = true;
      if (REDUCE) { settle(); paintStatic(); return; }
      t0 = performance.now();
      tLast = t0;
      raf = requestAnimationFrame(frame);
    }
    function stop() {
      live = false;
      cancelAnimationFrame(raf);
    }
    function paintStatic() {
      tNow = 12;
      ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
      ctx.clearRect(0, 0, W, H);
      ctx.globalCompositeOperation = 'lighter';
      ctx.lineCap = 'round';
      drawSpace(12);
      spawnFils(46, 1, 1, 0.34);
      for (var i = 0; i < fils.length; i++) {
        fils[i].born = 11.65; fils[i].life = 1; fils[i].sp = 1.4;
      }
      drawFils(12);
      drawRays(12);
      drawCore(12);
      ctx.globalCompositeOperation = 'source-over';
    }

    function resetState() {
      fils = []; sparks = []; waves = [];
      lit = 0; boomAt = -1;
      labels.forEach(function (L) { L.el.classList.remove('in'); L.shown = false; });
      rays.forEach(function (r) { r.p = 0; r.shown = false; });
      if (cfg.count) cfg.count.textContent = '已点亮 00 / ' + pad2(labels.length);
      root.style.transform = '';
      if (cfg.flash) cfg.flash.classList.remove('go');
    }

    /* ---- 选中 / 收起 ---- */
    function hueOf(fi) {
      for (var i = 0; i < labels.length; i++) {
        if (labels[i].fi === fi) {
          return parseInt(labels[i].el.style.getPropertyValue('--h'), 10) || 0;
        }
      }
      return 0;
    }
    function pick(fi) {
      if (sel === fi) { unpick(); return; }
      var wasOpen = sel >= 0;
      sel = fi;
      labels.forEach(function (L) {
        var on = L.fi === fi;
        L.el.classList.toggle('sel', on);
        L.el.setAttribute('aria-expanded', on ? 'true' : 'false');
      });
      labelBox.classList.add('focused');
      tick(FACTS[fi].tag.length);

      if (detailBox) {
        fillDetail(detailBox, fi, hueOf(fi));
        detailBox.classList.add('is-on');
      }
      if (MODAL) {
        root.classList.add('has-detail');
        if (!wasOpen) relayoutForDetail();
      }
      if (cfg.onPick) cfg.onPick(fi);
    }
    function unpick() {
      if (sel < 0) return;
      sel = -1;
      labels.forEach(function (L) {
        L.el.classList.remove('sel');
        L.el.setAttribute('aria-expanded', 'false');
      });
      labelBox.classList.remove('focused');
      if (detailBox) {
        if (cfg.guide) fillGuide(detailBox, cfg.guide);
        else detailBox.classList.remove('is-on');
      }
      if (MODAL) {
        root.classList.remove('has-detail');
        relayoutForDetail();
      }
    }
    /* 详情展开时把安全区让出来，整个星图顺势收拢 */
    /* 详情面板开合 → 让出一侧/底部，星图逐帧滑到新布局（爆发点不动） */
    function relayoutForDetail() {
      computePad();
      layout(true);
    }

    /* ---- 对外 ---- */
    var api = {
      isOpen: function () { return live; },
      t: function () { return tNow; },
      pick: pick, unpick: unpick,
      selected: function () { return sel; },
      labels: function () { return labels; },
      relayout: function () { resize(); layout(true); if (REDUCE) paintStatic(); },
      start: start, stop: stop
    };

    api.open = function (trigger) {
      lastTrigger = trigger || null;
      if (MODAL) {
        root.classList.add('is-open');
        root.setAttribute('aria-hidden', 'false');
        document.body.classList.add('is-locked');
        window.dispatchEvent(new CustomEvent('verbot:scroll-lock', { detail: { locked: true } }));
      }
      resize();
      layout();
      resetState();
      start();
      if (MODAL && cfg.focusEl) cfg.focusEl.focus();
    };
    api.close = function () {
      if (MODAL) {
        stop();
        root.classList.remove('is-open');
        root.classList.add('is-out');
        root.setAttribute('aria-hidden', 'true');
        document.body.classList.remove('is-locked');
        window.dispatchEvent(new CustomEvent('verbot:scroll-lock', { detail: { locked: false } }));
        root.style.transform = '';
        var d = detailBox;
        setTimeout(function () {
          root.classList.remove('is-out');
          labels.forEach(function (L) { L.el.classList.remove('in'); });
          fils = []; sparks = []; waves = [];
          if (d) d.classList.remove('is-on');
          if (cfg.onClose) cfg.onClose();
        }, 520);
        unpick();
        if (lastTrigger && lastTrigger.focus) lastTrigger.focus();
      } else {
        stop();
      }
    };
    api.replay = function () {
      stop();
      unpick();
      layout();
      resetState();
      start();
    };

    /* 尺寸变化（mini 宿主宽度不等于窗口宽度） */
    if (window.ResizeObserver && cfg.ro) {
      var rt;
      new ResizeObserver(function () {
        clearTimeout(rt);
        rt = setTimeout(function () { if (live) { resize(); layout(true); if (REDUCE) paintStatic(); } }, 160);
      }).observe(root);
    }
    return api;
  }

  /* ======================================================================
     实例 1 · 章节内的常驻星图
     ====================================================================== */
  var stage = qs('#smStage');
  var mini = null;
  if (stage && qs('#smCv')) {
    mini = makeEngine({
      root: stage, cv: qs('#smCv'), labels: qs('#smLabels'),
      detail: qs('#smDetail'),
      guide: HEAD,
      facts: HEAD.map(function (x, k) { return { idx: x.i, n: k }; }),
      charge: 0.1, seq: false, stagger: 0.11,
      cyRatio: 0.5, starDensity: 12000, filCap: 90, sparkCap: 160,
      countFn: function (W) { return W < 560 ? 4 : (W < 900 ? 5 : HEAD.length); },
      padFn: function (W, H, tight) {
        /* 底部要留给「全屏展开」那颗按钮，别让光线压到它身上 */
        return { x: tight ? 14 : 24, t: tight ? 20 : 26, b: tight ? 66 : 80 };
      },
      ro: true,
      onPick: function () {
        var g = qs('.sm-hint');
        if (g) g.classList.add('gone');
      }
    });

    if (mini) {
      var smDetail = qs('#smDetail');
      smDetail.classList.add('is-on');
      fillGuide(smDetail, HEAD);
      /* 引导态里的名字也能点，等价于点那条光线 */
      smDetail.addEventListener('click', function (e) {
        var c = e.target.closest ? e.target.closest('[data-pick]') : null;
        if (!c) return;
        e.preventDefault();
        mini.pick(parseInt(c.dataset.pick, 10));
      });
      /* 滚到才开跑，滚走就停 —— 常驻动画不能白烧电 */
      if (window.IntersectionObserver) {
        var started = false;
        new IntersectionObserver(function (es) {
          es.forEach(function (e) {
            if (e.isIntersecting) {
              if (!started) { started = true; mini.open(); }
              else mini.start();
            } else {
              mini.stop();
            }
          });
        }, { rootMargin: '160px' }).observe(stage);
      } else {
        mini.open();
      }
    }
  }

  /* ======================================================================
     实例 2 · 全屏爆发浮层
     ====================================================================== */
  var full = null;
  var overlay = qs('#bang');
  if (overlay && qs('#bangCv')) {
    full = makeEngine({
      root: overlay, cv: qs('#bangCv'), labels: qs('#bangLabels'),
      detail: qs('#bangDetail'), flash: qs('#bangFlash'), count: qs('#bangCount'),
      focusEl: qs('#bangClose'),
      facts: FACTS.map(function (_, i) { return { idx: i, n: i }; }),
      charge: 0.62, seq: true, modal: true, stagger: 0.055,
      cyRatio: 0.47,
      onClose: function () { if (mini) mini.start(); },
      /* 竖向空间不够就少点几根，别把光线挤到叠字 */
      countFn: function (W, H) {
        if (W < 760) return W < 420 ? 6 : 8;
        return Math.max(8, Math.min(FACTS.length, Math.floor((H - 240) / 54)));
      },
      padFn: function (W, H, tight) {
        var x = tight ? 10 : 26;
        var out = { l: x, r: x, t: tight ? 112 : 128, b: tight ? 96 : 108 };
        var dt = qs('#bangDetail');
        if (overlay.classList.contains('has-detail') && dt) {
          if (tight) {
            /* 窄屏：详情卡是底部抽屉，按实测高度腾出下方 */
            out.b = Math.min(dt.offsetHeight + 82, H - 150);
          } else {
            /* 宽屏：贴右侧停靠，只让出一列，12 条光线不会挤成一团 */
            out.r = Math.min(420, W * 0.38) + 40;
          }
        }
        return out;
      }
    });
  }

  /* ======================================================================
     触发器：按钮 / 悬浮球 / 首次自动播放
     ====================================================================== */
  if (full) {
    document.addEventListener('click', function (e) {
      var t = e.target.closest ? e.target.closest('[data-bang]') : null;
      if (t) {
        e.preventDefault();
        if (mini) mini.stop();
        full.open(t);
        return;
      }
      if (!full.isOpen()) return;
      if (e.target.closest && e.target.closest('.bang-lb,.bang-detail,#bangReplay,#bangClose')) return;
      /* 爆发瞬间的误点忽略 */
      if (full.t() < 0.97) return;
      var el = e.target;
      if (el === overlay || el === qs('#bangCv') || el.classList.contains('bang-bg') ||
          el === qs('#bangLabels')) {
        if (full.selected() >= 0) full.unpick(); else full.close();
      }
    });

    document.addEventListener('keydown', function (e) {
      if (!full.isOpen()) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        if (full.selected() >= 0) full.unpick(); else full.close();
        return;
      }
      /* 方向键在星图上跳节点，Enter / Space 展开 */
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown' || e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
        var ls = full.labels();
        if (!ls.length) return;
        e.preventDefault();
        var cur = full.selected();
        var at = 0;
        ls.forEach(function (L, i) { if (L.fi === cur) at = i; });
        var step = (e.key === 'ArrowRight' || e.key === 'ArrowDown') ? 1 : -1;
        var nx = ls[(at + step + ls.length) % ls.length];
        full.pick(nx.fi);
        nx.el.focus();
      }
    });

    var rb = qs('#bangReplay');
    if (rb) rb.addEventListener('click', function (e) {
      e.stopPropagation();
      full.replay();
    });
    var cb = qs('#bangClose');
    if (cb) cb.addEventListener('click', function (e) {
      e.stopPropagation();
      full.close();
    });

    /* 详情面板的收起按钮：两张面板共用一个类，按宿主分派 */
    document.addEventListener('click', function (e) {
      var x = e.target.closest ? e.target.closest('.dt-close') : null;
      if (!x) return;
      e.preventDefault();
      e.stopPropagation();
      var box = x.closest('.bang-detail');
      if (box && box.id === 'smDetail' && mini) mini.unpick();
      else if (full) full.unpick();
    });

    /* 详情面板里的「去工作台看看」：先收起浮层，再借道 app.js 的 Lenis 滚动 */
    document.addEventListener('click', function (e) {
      var a = e.target.closest ? e.target.closest('.dt-link') : null;
      if (!a) return;
      e.preventDefault();
      var href = a.getAttribute('href');
      function go() { window.dispatchEvent(new CustomEvent('verbot:scroll-to', { detail: { target: href } })); }
      if (mini) mini.unpick();
      if (full.isOpen()) { full.close(); setTimeout(go, 420); } else go();
    });

    /* 首次进入自动播放一次，之后不再打扰 */
    var AUTO = 'verbot.bang.auto';
    var seen = false;
    try { seen = localStorage.getItem(AUTO) === '1'; } catch (err) { seen = false; }
    function autoOnce() {
      if (seen || REDUCE || !full) return;
      seen = true;
      try { localStorage.setItem(AUTO, '1'); } catch (err) { /* 隐私模式就算了 */ }
      setTimeout(function () {
        if (overlay.classList.contains('is-open')) return;
        if (window.scrollY > 200) return;
        full.open(qs('[data-bang]'));
      }, 1100);
    }
    window.addEventListener('verbot:pre-done', autoOnce, { once: true });
    /* app.js 没派发也不卡住 */
    setTimeout(autoOnce, 4200);

    window.addEventListener('resize', function () {
      if (full.isOpen()) full.relayout();
    }, { passive: true });
  }

  /* ======================================================================
     悬浮球：滚过星图之后，随时还能再爆一次（点击由 [data-bang] 统一接管）
     ====================================================================== */
  var orb = qs('#bangOrb');
  if (orb && full && window.IntersectionObserver && stage) {
    new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        orb.classList.toggle('is-on', !e.isIntersecting && e.boundingClientRect.top < 0);
      });
    }, { threshold: 0 }).observe(stage);
  }
})();

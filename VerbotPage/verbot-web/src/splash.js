/* ==========================================================================
   Verbot 开屏动画「一声唤起 · 炫彩版」
  -------------------------------------------------------------------------
   无依赖单文件模块：自己注入样式与节点，可直接接进任意页面。

     VerbotSplash.play({ full: true, target: navMark, tagline: '…',
                         onReveal: fn, onDone: fn })

   叙事（约 3.4 秒，点按或回车随时跳过）：
     深空星云里，品牌星核点亮并聚能 → 一圈声纹荡开 →
     六个光点化身彗星沿弧线飞出，拖出彗尾与火花，各就各位 →
     光丝把每个光点连回星核，节点逐一确认脉冲 →
     字标以渐变光浮现 → 收场：白闪 + 双重冲击波，光点带尾迹收回星核 →
     星核飞进导航栏，页面显影。

   视觉与「宇宙大爆发」同一 DNA：星空、星云、光焰、冲击波，但只用品牌蓝。
   系统开启「减少动态效果」时显示静态字标并立即让路。
   ========================================================================== */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.VerbotSplash = factory();
})(typeof window !== 'undefined' ? window : this, function () {
  'use strict';

  var CSS = [
    '.vbs{position:fixed;inset:0;z-index:4000;display:grid;place-items:center;overflow:hidden;',
    '  background:#060d1c;color:#eef4fb;',
    '  font-family:"Plus Jakarta Sans","PingFang SC","HarmonyOS Sans SC","MiSans","Microsoft YaHei UI","Microsoft YaHei",system-ui,sans-serif;',
    '  transition:opacity .5s cubic-bezier(.4,0,.2,1)}',
    '.vbs.is-out{opacity:0;pointer-events:none}',
    '.vbs-cv{position:absolute;inset:0;width:100%;height:100%;display:block}',
    '.vbs-in{position:relative;display:flex;flex-direction:column;align-items:center;gap:26px;will-change:transform}',
    '.vbs-brand{position:relative;display:grid;place-items:center;height:96px;will-change:transform;',
    '  transition:transform .7s cubic-bezier(.2,.8,.2,1)}',
    '.vbs-tile{position:relative;z-index:2;width:92px;height:92px;border-radius:26px;display:grid;place-items:center;',
    '  background:linear-gradient(145deg,#8FC2FF 0%,#5AA9FF 40%,#1B6FE0 100%);',
    '  box-shadow:0 18px 48px -16px rgba(27,111,224,.85),0 0 90px -18px rgba(90,169,255,.65),inset 0 1px 0 rgba(255,255,255,.45);',
    '  will-change:transform;transform-origin:50% 50%;',
    '  transition:transform .62s cubic-bezier(.76,0,.24,1),box-shadow .5s}',
    '.vbs-tile svg{width:52px;height:52px;color:#fff;overflow:visible;filter:drop-shadow(0 0 10px rgba(255,255,255,.6))}',
    '.vbs-tile svg path{stroke-dasharray:1;stroke-dashoffset:1}',
    'html:not(.vbs-still) .vbs-tile svg path{animation:vbsDraw .9s cubic-bezier(.2,.8,.2,1) .18s forwards}',
    '@keyframes vbsDraw{to{stroke-dashoffset:0}}',
    'html:not(.vbs-still) .vbs.is-in .vbs-tile{animation:vbsPop .66s cubic-bezier(.2,1.35,.32,1) both}',
    '@keyframes vbsPop{from{transform:scale(.34) rotate(-9deg);opacity:0}to{transform:scale(1) rotate(0);opacity:1}}',
    /* 旋转能量环（与 btn-bang 同款手法，收敛为品牌蓝） */
    '@property --vbA{syntax:\'<angle>\';initial-value:0deg;inherits:false}',
    '.vbs-tile::after{content:"";position:absolute;inset:-7px;border-radius:32px;z-index:-1;padding:1.6px;',
    '  background:conic-gradient(from var(--vbA),rgba(143,194,255,0) 0 18%,#8FC2FF 32%,#DCEBFF 44%,rgba(143,194,255,0) 58% 100%);',
    '  -webkit-mask:linear-gradient(#000,#000) content-box,linear-gradient(#000,#000);',
    '  -webkit-mask-composite:xor;mask:linear-gradient(#000,#000) content-box,linear-gradient(#000,#000);mask-composite:exclude;',
    '  animation:vbsSpin 3.2s linear infinite;opacity:.9}',
    '@keyframes vbsSpin{to{--vbA:360deg}}',
    '.vbs-word{position:absolute;left:calc(100% + 20px);top:50%;transform:translateY(-50%);display:flex;white-space:nowrap;',
    '  font-size:62px;font-weight:800;letter-spacing:-.035em;line-height:1;color:#f2f7ff}',
    '.vbs-word i{display:block;font-style:normal;overflow:hidden}',
    '.vbs-word i b{display:block;font-weight:800;',
    '  background:linear-gradient(102deg,#BFD9FF 0%,#FFFFFF 46%,#8FC2FF 100%);',
    '  -webkit-background-clip:text;background-clip:text;color:transparent;',
    '  text-shadow:0 0 34px rgba(143,194,255,.4);',
    '  transform:translateY(112%) rotateX(-52deg) scale(.92);opacity:0;filter:blur(7px);transform-origin:50% 100%}',
    'html:not(.vbs-still) .vbs.is-word .vbs-word i b{animation:vbsRise .72s cubic-bezier(.2,.9,.2,1) forwards;',
    '  animation-delay:calc(var(--i) * 40ms)}',
    '@keyframes vbsRise{to{transform:none;opacity:1;filter:blur(0)}}',
    'html.vbs-still .vbs-word i b{transform:none;opacity:1;filter:none}',
    '.vbs-tag{margin:0;font-size:15px;line-height:1.6;letter-spacing:.14em;color:rgba(200,222,255,.78);',
    '  opacity:0;transform:translateY(10px);',
    '  transition:opacity .6s cubic-bezier(.2,.8,.2,1),transform .6s cubic-bezier(.2,.8,.2,1)}',
    '.vbs.is-tag .vbs-tag{opacity:1;transform:none}',
    '.vbs.is-out .vbs-tag{opacity:0;transition-duration:.3s}',
    '.vbs.is-out .vbs-word{opacity:0;filter:blur(6px);transition:opacity .34s,filter .34s}',
    '.vbs.is-out .vbs-brand{transform:none !important;transition:transform .34s}',
    '.vbs.is-out .vbs-tile{box-shadow:0 6px 16px -8px rgba(27,111,224,.6)}',
    '.vbs.is-out .vbs-tile::after{animation:none;opacity:.35;transition:opacity .3s}',
    '@media (max-width:640px){.vbs-word{font-size:44px;left:calc(100% + 14px)}.vbs-tile{width:78px;height:78px;border-radius:22px}.vbs-tile svg{width:44px;height:44px}.vbs-brand{height:80px}}',
    '@media (prefers-reduced-motion:reduce){.vbs-tile::after{animation:none}}'
  ].join('\n');

  var STAR = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path pathLength="1" d="M12 3l3.1 5.9L21 11l-5.9 2.1L12 19l-3.1-5.9L3 11l5.9-2.1z"/></svg>';

  var current = null;
  var TAU = Math.PI * 2;

  function clamp01(p) { return p < 0 ? 0 : p > 1 ? 1 : p; }
  function seg(t, a, b) { return clamp01((t - a) / (b - a)); }
  function out3(p) { return 1 - Math.pow(1 - p, 3); }
  function in3(p) { return p * p * p; }
  function lerp(a, b, p) { return a + (b - a) * p; }
  function bez(x0, y0, cx, cy, x1, y1, p) {
    var m = 1 - p;
    return [m * m * x0 + 2 * m * p * cx + p * p * x1, m * m * y0 + 2 * m * p * cy + p * p * y1];
  }

  function injectCss() {
    if (document.getElementById('vbs-style')) return;
    var st = document.createElement('style');
    st.id = 'vbs-style';
    st.textContent = CSS;
    document.head.appendChild(st);
  }

  function play(opts) {
    opts = opts || {};
    if (current) current.exit(true);
    injectCss();

    var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var full = !reduce && opts.full !== false;
    var html = document.documentElement;
    var root = document.createElement('div');
    root.className = 'vbs is-in';
    root.setAttribute('role', 'status');
    root.setAttribute('aria-label', opts.label || 'Verbot 正在启动');

    var word = (opts.word || 'Verbot');
    var letters = '';
    for (var i = 0; i < word.length; i++) {
      letters += '<i><b style="--i:' + i + '">' + word.charAt(i) + '</b></i>';
    }
    root.innerHTML =
      '<canvas class="vbs-cv" aria-hidden="true"></canvas>' +
      '<div class="vbs-in">' +
        '<div class="vbs-brand"><span class="vbs-tile">' + STAR + '</span>' +
        '<span class="vbs-word" aria-hidden="true">' + letters + '</span></div>' +
        (opts.tagline === '' ? '' : '<p class="vbs-tag">' + (opts.tagline || '一句话，唤起你的 AI 帮手') + '</p>') +
      '</div>';
    document.body.appendChild(root);

    var cv = root.querySelector('.vbs-cv');
    var ctx = cv.getContext('2d');
    var brand = root.querySelector('.vbs-brand');
    var tile = root.querySelector('.vbs-tile');
    var wordEl = root.querySelector('.vbs-word');

    /* ---- 时间轴（秒） ---- */
    var T = full ? {
      ripple: 0.32, rippleGap: 0.15, rippleLife: 1.3,
      launch: 0.7, launchDur: 0.56, launchGap: 0.06,
      thread: 1.32, threadDur: 0.4, threadGap: 0.05,
      pulse: 1.62, pulseGap: 0.08,
      word: 1.86, tag: 2.52, ready: 3.3
    } : {
      ripple: 0.2, rippleGap: 0.14, rippleLife: 0.9,
      launch: 99, launchDur: 0.1, launchGap: 0,
      thread: 99, threadDur: 0.1, threadGap: 0,
      pulse: 99, pulseGap: 0,
      word: 0.34, tag: 0.5, ready: 0.95
    };

    var N = 6;
    var base = [];
    for (var k = 0; k < N; k++) base.push(-Math.PI / 2 + (k / N) * TAU);

    var W = 0, H = 0, DPR = 1;
    var t0 = performance.now();
    var state = 'in';
    var tExit = 0;
    var frozen = null;
    var raf = 0;
    var done = false;
    var pageReady = document.readyState === 'complete';
    var revealed = false;

    var readyFlag = pageReady;
    window.addEventListener('load', function () { readyFlag = true; });
    if (opts.ready && typeof opts.ready.then === 'function') {
      opts.ready.then(function () { readyFlag = true; }, function () { readyFlag = true; });
    }

    /* ---- 背景：星点 + 星云 ---- */
    var stars = [], nebs = [];
    function buildSpace() {
      stars = [];
      var n = Math.round((W * H) / 16000);
      for (var i = 0; i < n; i++) {
        stars.push({
          x: Math.random() * W, y: Math.random() * H,
          r: Math.random() < .85 ? 1 : 1.7,
          a: .18 + Math.random() * .55,
          sp: .5 + Math.random() * 1.6, ph: Math.random() * TAU
        });
      }
      nebs = [];
      var hues = [214, 198, 232, 208];
      for (var j = 0; j < 4; j++) {
        nebs.push({
          x: Math.random() * W, y: Math.random() * H,
          r: Math.min(W, H) * (.22 + Math.random() * .26),
          h: hues[j], a: .05 + Math.random() * .04,
          sp: .1 + Math.random() * .14, ph: Math.random() * TAU
        });
      }
    }

    function resize() {
      DPR = Math.min(2, window.devicePixelRatio || 1);
      W = root.clientWidth || window.innerWidth;
      H = root.clientHeight || window.innerHeight;
      cv.width = Math.round(W * DPR);
      cv.height = Math.round(H * DPR);
      ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
      buildSpace();
    }
    resize();
    window.addEventListener('resize', resize);

    function tileCenter() {
      var r = tile.getBoundingClientRect();
      return [(r.left + r.right) / 2, (r.top + r.bottom) / 2, r.width];
    }

    /* ---- 火花粒子 ---- */
    var sparks = [];
    function spark(x, y, vx, vy, life, r) {
      if (sparks.length > 220) return;
      sparks.push({ x: x, y: y, vx: vx, vy: vy, age: 0, life: life, r: r });
    }

    /* ---- 彗尾 ---- */
    var trails = [];
    for (var ti = 0; ti < N; ti++) trails.push([]);
    function pushTrail(i, x, y) {
      var tr = trails[i];
      tr.push([x, y]);
      if (tr.length > 15) tr.shift();
    }

    /* ---- 绘制 ---- */
    function drawSpace(t) {
      var g = ctx.createRadialGradient(W / 2, H * .46, 0, W / 2, H * .46, Math.max(W, H) * .82);
      g.addColorStop(0, '#122a4e');
      g.addColorStop(.42, '#0a1a33');
      g.addColorStop(1, '#060d1c');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, W, H);

      for (var j = 0; j < nebs.length; j++) {
        var nb = nebs[j];
        var nx = nb.x + Math.sin(t * nb.sp + nb.ph) * 34;
        var ny = nb.y + Math.cos(t * nb.sp * .8 + nb.ph) * 26;
        var nr = nb.r * (1 + Math.sin(t * .3 + nb.ph) * .08);
        var ng = ctx.createRadialGradient(nx, ny, 0, nx, ny, nr);
        var na = nb.a * (.72 + .28 * Math.sin(t * .5 + nb.ph));
        ng.addColorStop(0, 'hsla(' + nb.h + ',88%,66%,' + na.toFixed(3) + ')');
        ng.addColorStop(1, 'hsla(' + nb.h + ',88%,66%,0)');
        ctx.fillStyle = ng;
        ctx.beginPath(); ctx.arc(nx, ny, nr, 0, TAU); ctx.fill();
      }

      for (var i = 0; i < stars.length; i++) {
        var s = stars[i];
        var al = s.a * (.4 + .6 * Math.abs(Math.sin(t * s.sp + s.ph)));
        ctx.fillStyle = 'rgba(214,232,255,' + al.toFixed(3) + ')';
        ctx.fillRect(s.x, s.y, s.r, s.r);
      }
    }

    function ripple(x, y, p, maxR, rgb, w0) {
      var r = lerp(30, maxR, out3(p));
      ctx.beginPath();
      ctx.arc(x, y, r, 0, TAU);
      ctx.lineWidth = lerp(w0 || 1.6, 0.4, p);
      ctx.strokeStyle = 'rgba(' + rgb + ',' + (0.5 * (1 - p) * (1 - p)).toFixed(3) + ')';
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(x, y, r * .96, 0, TAU);
      ctx.lineWidth = .7;
      ctx.strokeStyle = 'rgba(220,235,255,' + (0.22 * (1 - p) * (1 - p)).toFixed(3) + ')';
      ctx.stroke();
    }

    function drawCore(t, c) {
      var cx = c[0], cy = c[1], half = c[2] / 2;
      var chargeP = seg(t, 0, T.launch);

      /* 大光晕 */
      var pulse = 1 + Math.sin(t * 1.5) * .06;
      var gg = ctx.createRadialGradient(cx, cy, 0, cx, cy, half * 6.4 * pulse);
      gg.addColorStop(0, 'rgba(90,169,255,.5)');
      gg.addColorStop(.38, 'rgba(27,111,224,.22)');
      gg.addColorStop(1, 'rgba(27,111,224,0)');
      ctx.fillStyle = gg;
      ctx.beginPath(); ctx.arc(cx, cy, half * 6.4 * pulse, 0, TAU); ctx.fill();

      /* 聚能环：飞出前从大收小，吸入粒子 */
      if (full && chargeP > 0 && chargeP < 1) {
        var rr = lerp(half * 7.4, half * 1.5, out3(chargeP));
        ctx.beginPath(); ctx.arc(cx, cy, rr, 0, TAU);
        ctx.lineWidth = 1.4;
        ctx.strokeStyle = 'rgba(143,194,255,' + (.12 + .34 * chargeP).toFixed(3) + ')';
        ctx.stroke();
        ctx.beginPath(); ctx.arc(cx, cy, rr * .68, 0, TAU);
        ctx.lineWidth = .8;
        ctx.strokeStyle = 'rgba(90,169,255,' + (.1 + .2 * chargeP).toFixed(3) + ')';
        ctx.stroke();
        if (Math.random() < .8) {
          var a = Math.random() * TAU;
          var rad = half * (2.2 + Math.random() * 4.6);
          var life = .3 + Math.random() * .3;
          spark(cx + Math.cos(a) * rad, cy + Math.sin(a) * rad,
            -Math.cos(a) * rad / life, -Math.sin(a) * rad / life,
            life, .7 + Math.random() * .9);
        }
      }

      /* 旋转四向光焰（与大爆发 drawCore 同手法） */
      var rot = t * .42, L = half * (2.6 + 1.6 * Math.sin(t * 1.1));
      for (var i = 0; i < 4; i++) {
        var an = rot + i * Math.PI / 2;
        var lg = ctx.createLinearGradient(cx, cy, cx + Math.cos(an) * L, cy + Math.sin(an) * L);
        lg.addColorStop(0, 'rgba(200,225,255,.6)');
        lg.addColorStop(1, 'rgba(143,194,255,0)');
        ctx.strokeStyle = lg;
        ctx.lineWidth = i % 2 ? 1.1 : 2.3;
        ctx.beginPath();
        ctx.moveTo(cx - Math.cos(an) * L * .4, cy - Math.sin(an) * L * .4);
        ctx.lineTo(cx + Math.cos(an) * L, cy + Math.sin(an) * L);
        ctx.stroke();
      }
    }

    function drawDots(t, c) {
      var cx = c[0], cy = c[1], half = c[2] / 2;
      var R = half * 2.66;
      var drift = Math.max(0, t - T.launch) * .3;

      for (var i = 0; i < N; i++) {
        var s = i * T.launchGap;
        var lp = out3(seg(t, T.launch + s, T.launch + s + T.launchDur));
        if (lp <= 0) continue;

        var ang = base[i] + drift;
        var tx = cx + Math.cos(ang) * R;
        var ty = cy + Math.sin(ang) * R * .84;
        var side = i % 2 ? 1 : -1;
        var ca = ang + side * .95;
        var qx = cx + Math.cos(ca) * R * .62;
        var qy = cy + Math.sin(ca) * R * .52;
        var p = bez(cx, cy, qx, qy, tx, ty, lp);

        var alpha = 1, pull = 0, px = p[0], py = p[1];
        if (state === 'out' && frozen && frozen[i]) {
          pull = in3(seg((performance.now() - tExit) / 1000, .02 + i * .016, .4 + i * .016));
          px = lerp(frozen[i][0], cx, pull);
          py = lerp(frozen[i][1], cy, pull);
          alpha = 1 - pull * .55;
        }

        /* 光丝：星核边缘 → 光点 */
        var tp = out3(seg(t, T.thread + i * T.threadGap, T.thread + i * T.threadGap + T.threadDur));
        if (state === 'out') tp *= 1 - in3(seg((performance.now() - tExit) / 1000, 0, .3));
        if (tp > 0) {
          var dx = px - cx, dy = py - cy, len = Math.hypot(dx, dy) || 1;
          var ex = cx + (dx / len) * (half * .92), ey = cy + (dy / len) * (half * .92);
          var breath = .78 + .22 * Math.sin(t * 2 + i * 1.7);
          ctx.beginPath();
          ctx.moveTo(ex, ey);
          ctx.lineTo(lerp(ex, px, tp), lerp(ey, py, tp));
          ctx.lineWidth = 1.1;
          ctx.strokeStyle = 'rgba(143,194,255,' + (.4 * tp * alpha * breath).toFixed(3) + ')';
          ctx.stroke();
        }

        /* 彗尾 */
        pushTrail(i, px, py);
        var tr = trails[i];
        if (tr.length > 1) {
          for (var q = 1; q < tr.length; q++) {
            var fade = (q / tr.length) * .5 * alpha;
            ctx.beginPath();
            ctx.moveTo(tr[q - 1][0], tr[q - 1][1]);
            ctx.lineTo(tr[q][0], tr[q][1]);
            ctx.lineWidth = (q / tr.length) * 3.4;
            ctx.strokeStyle = 'rgba(120,180,255,' + fade.toFixed(3) + ')';
            ctx.stroke();
          }
        }

        /* 光晕与光点 */
        var rr = (3.4 + (i % 3) * .6) * Math.min(1, lp * 2.4);
        var gl = ctx.createRadialGradient(px, py, 0, px, py, rr * 6);
        gl.addColorStop(0, 'rgba(120,180,255,' + (.55 * alpha).toFixed(3) + ')');
        gl.addColorStop(1, 'rgba(120,180,255,0)');
        ctx.fillStyle = gl;
        ctx.beginPath(); ctx.arc(px, py, rr * 6, 0, TAU); ctx.fill();
        ctx.beginPath();
        ctx.arc(px, py, rr, 0, TAU);
        ctx.fillStyle = 'rgba(240,248,255,' + alpha.toFixed(3) + ')';
        ctx.fill();

        /* 飞行途中喷火花 */
        if (full && state === 'in' && lp > .06 && lp < .98 && Math.random() < .5) {
          var va = Math.atan2(py - cy, px - cx) + (Math.random() - .5) * 1.2;
          spark(px, py, Math.cos(va) * -(40 + Math.random() * 120), Math.sin(va) * -(40 + Math.random() * 120),
            .35 + Math.random() * .5, .5 + Math.random() * .9);
        }

        /* 各就各位的确认脉冲 */
        var pp = (t - T.pulse - i * T.pulseGap) / .55;
        if (pp > 0 && pp < 1) {
          ctx.beginPath();
          ctx.arc(px, py, lerp(rr + 2, rr + 16, out3(pp)), 0, TAU);
          ctx.lineWidth = 1.3;
          ctx.strokeStyle = 'rgba(220,235,255,' + (.7 * (1 - pp)).toFixed(3) + ')';
          ctx.stroke();
        }
      }
    }

    function drawSparks(dt) {
      for (var i = sparks.length - 1; i >= 0; i--) {
        var s = sparks[i];
        s.age += dt;
        if (s.age >= s.life) { sparks.splice(i, 1); continue; }
        var ox = s.x, oy = s.y;
        s.x += s.vx * dt; s.y += s.vy * dt;
        s.vx *= .965; s.vy *= .965;
        var kk = 1 - s.age / s.life;
        ctx.beginPath();
        ctx.moveTo(ox, oy); ctx.lineTo(s.x, s.y);
        ctx.lineWidth = s.r * kk + .25;
        ctx.strokeStyle = 'rgba(170,215,255,' + (kk * .8).toFixed(3) + ')';
        ctx.stroke();
      }
    }

    /* 退场冲击波与白闪 */
    var waves = [], flash = 0;
    function shock() {
      flash = 1;
      for (var k = 0; k < 3; k++) {
        waves.push({ age: 0, life: .9 + k * .3, w: 3 - k * .7, max: Math.max(W, H) * (.34 + k * .16) });
      }
      var c = tileCenter();
      for (var i = 0; i < 90; i++) {
        var a = Math.random() * TAU;
        var sp = 160 + Math.random() * 560;
        spark(c[0], c[1], Math.cos(a) * sp, Math.sin(a) * sp,
          .5 + Math.random() * .8, .7 + Math.random() * 1.2);
      }
    }
    function drawWaves(dt, c) {
      if (flash > 0) {
        flash = Math.max(0, flash - dt * 2.6);
        var fg = ctx.createRadialGradient(c[0], c[1], 0, c[0], c[1], Math.max(W, H) * .5);
        var fa = flash * flash * .5;
        fg.addColorStop(0, 'rgba(235,244,255,' + fa.toFixed(3) + ')');
        fg.addColorStop(.5, 'rgba(143,194,255,' + (fa * .5).toFixed(3) + ')');
        fg.addColorStop(1, 'rgba(143,194,255,0)');
        ctx.fillStyle = fg;
        ctx.fillRect(0, 0, W, H);
      }
      for (var i = waves.length - 1; i >= 0; i--) {
        var w = waves[i];
        w.age += dt;
        var p = w.age / w.life;
        if (p >= 1) { waves.splice(i, 1); continue; }
        var e = 1 - Math.pow(1 - p, 3);
        var r = e * w.max;
        var a = Math.pow(1 - p, 2);
        ctx.beginPath(); ctx.arc(c[0], c[1], r, 0, TAU);
        ctx.lineWidth = w.w * (1 - p * .55);
        ctx.strokeStyle = 'rgba(143,194,255,' + (a * .5).toFixed(3) + ')';
        ctx.stroke();
        ctx.beginPath(); ctx.arc(c[0], c[1], r * .985, 0, TAU);
        ctx.lineWidth = .8;
        ctx.strokeStyle = 'rgba(235,244,255,' + (a * .3).toFixed(3) + ')';
        ctx.stroke();
      }
    }

    var lastNow = t0;
    function frame(now) {
      if (state === 'done') return;
      var dt = Math.min(.05, (now - lastNow) / 1000) || .016;
      lastNow = now;
      var t = (now - t0) / 1000;
      var te = state === 'out' ? (now - tExit) / 1000 : 0;
      var c = tileCenter();

      ctx.clearRect(0, 0, W, H);
      drawSpace(t);

      /* 声纹 */
      var nR = full ? 3 : 1;
      for (var a = 0; a < nR; a++) {
        var rp = (t - T.ripple - a * T.rippleGap) / T.rippleLife;
        if (rp > 0 && rp < 1) ripple(c[0], c[1], rp, Math.max(200, Math.min(W, H) * .36), '143,194,255', 1.8);
      }
      if (state === 'out') {
        var rp2 = te / .9;
        if (rp2 > 0 && rp2 < 1) ripple(c[0], c[1], rp2, Math.max(220, Math.min(W, H) * .42), '191,243,255', 2.2);
      }

      if (full) {
        drawCore(t, c);
        drawDots(t, c);
        drawWaves(dt, c);
        drawSparks(dt);
      }

      if (state === 'in') {
        if (t >= T.word) root.classList.add('is-word');
        if (t >= T.tag) root.classList.add('is-tag');
        if (t >= T.word && !root.__shifted) {
          root.__shifted = true;
          var halfw = (wordEl.offsetWidth + 20) / 2;
          brand.style.transform = 'translateX(' + (-halfw).toFixed(1) + 'px)';
        }
        if ((t >= T.ready && readyFlag) || t >= T.ready + 1.6) exit(false);
      } else if (te > 1.15) {
        finish();
        return;
      }
      raf = requestAnimationFrame(frame);
    }

    /* ---- 退场 ---- */
    function exit(immediate) {
      if (state !== 'in') return;
      state = 'out';
      tExit = performance.now();
      if (full) {
        var c = tileCenter();
        frozen = [];
        var R = c[2] / 2 * 2.66;
        var drift = Math.max(0, (tExit - t0) / 1000 - T.launch) * .3;
        for (var i = 0; i < N; i++) {
          var lp = out3(seg((tExit - t0) / 1000, T.launch + i * T.launchGap, T.launch + i * T.launchGap + T.launchDur));
          if (lp <= 0) { frozen.push(null); continue; }
          var ang = base[i] + drift;
          frozen.push([c[0] + Math.cos(ang) * R, c[1] + Math.sin(ang) * R * .84]);
        }
        shock();
      }
      if (!revealed) { revealed = true; if (opts.onReveal) opts.onReveal(); }
      if (immediate) { finish(); return; }

      root.classList.add('is-out');
      root.setAttribute('aria-hidden', 'true');

      /* 星核飞向导航栏的品牌标 */
      var target = opts.target;
      if (target && target.getBoundingClientRect) {
        var A = tile.getBoundingClientRect();
        var B = target.getBoundingClientRect();
        var sc = B.width / (A.width || 1);
        tile.style.transition = 'transform .62s cubic-bezier(.76,0,.24,1) .24s, box-shadow .5s ease .24s';
        tile.style.transform = 'translate(' + (B.left + B.width / 2 - (A.left + A.width / 2)).toFixed(1) + 'px,' +
          (B.top + B.height / 2 - (A.top + A.height / 2)).toFixed(1) + 'px) scale(' + sc.toFixed(3) + ')';
      } else {
        tile.style.transition = 'transform .5s cubic-bezier(.4,0,.2,1), opacity .5s';
        tile.style.transform = 'scale(.6)';
        tile.style.opacity = '0';
      }
    }

    function finish() {
      if (done) return;
      done = true;
      state = 'done';
      cancelAnimationFrame(raf);
      window.removeEventListener('resize', resize);
      root.removeEventListener('pointerdown', onDown);
      document.removeEventListener('keydown', onKey);
      root.remove();
      current = null;
      if (opts.onDone) opts.onDone();
    }

    function onDown(e) { e.preventDefault(); exit(false); }
    function onKey(e) {
      if (e.key === 'Escape' || e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') { e.preventDefault(); exit(false); }
    }
    root.addEventListener('pointerdown', onDown);
    document.addEventListener('keydown', onKey);

    if (reduce) html.classList.add('vbs-still');
    current = { exit: exit, el: root };
    if (reduce) {
      /* 静态一帧：星空底 + 字标，随即让路 */
      drawSpace(4.2);
      exit(true);
      return current;
    }

    raf = requestAnimationFrame(frame);
    return current;
  }

  return { play: play, skip: function () { if (current) current.exit(false); } };
});

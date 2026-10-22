/* ==========================================================================
   AURORA · app.js
   Preloader → Lenis/GSAP → Cursor → Hero → Marquees → Horizontal →
   Manifesto → Stats → Bento → Flow → Voices → Auth → Theme
   ========================================================================== */
(function () {
  'use strict';

  var qs  = function (s, c) { return (c || document).querySelector(s); };
  var qsa = function (s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); };
  var REDUCE = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var FINE   = window.matchMedia('(hover:hover) and (pointer:fine)').matches;
  var hasGSAP = typeof window.gsap !== 'undefined';
  var hasST   = typeof window.ScrollTrigger !== 'undefined';

  if (hasGSAP && hasST) gsap.registerPlugin(ScrollTrigger);

  /* ======================================================================
     0 · SOUND
     ====================================================================== */
  var soundOn = false, actx = null;
  function beep(freq, dur, gain) {
    if (!soundOn) return;
    try {
      actx = actx || new (window.AudioContext || window.webkitAudioContext)();
      var o = actx.createOscillator(), g = actx.createGain();
      o.type = 'sine'; o.frequency.value = freq || 660;
      g.gain.setValueAtTime(gain || 0.026, actx.currentTime);
      g.gain.exponentialRampToValueAtTime(0.0001, actx.currentTime + (dur || 0.07));
      o.connect(g); g.connect(actx.destination);
      o.start(); o.stop(actx.currentTime + (dur || 0.07));
    } catch (e) { /* noop */ }
  }
  var soundBtn = qs('#soundBtn');
  soundBtn.addEventListener('click', function () {
    soundOn = !soundOn;
    soundBtn.classList.toggle('on', soundOn);
    if (soundOn) beep(880, 0.09, 0.03);
  });

  /* ======================================================================
     1 · TEXT SPLITTERS
     ====================================================================== */
  function splitChars(root, cls) {
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    var nodes = [], n;
    while ((n = walker.nextNode())) if (n.textContent.length) nodes.push(n);
    nodes.forEach(function (node) {
      var frag = document.createDocumentFragment();
      Array.prototype.forEach.call(node.textContent, function (ch) {
        var s = document.createElement('span');
        s.className = cls || 'ch';
        s.textContent = ch === ' ' ? '\u00A0' : ch;
        frag.appendChild(s);
      });
      node.parentNode.replaceChild(frag, node);
    });
    return qsa('.' + (cls || 'ch'), root);
  }

  function splitWords(root) {
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    var nodes = [], n;
    while ((n = walker.nextNode())) if (n.textContent.length) nodes.push(n);
    nodes.forEach(function (node) {
      var accent = node.parentNode.classList && node.parentNode.classList.contains('acc-src');
      var frag = document.createDocumentFragment();
      Array.prototype.forEach.call(node.textContent, function (ch) {
        if (ch === ' ' || ch === '\n') { frag.appendChild(document.createTextNode('\u00A0')); return; }
        var s = document.createElement('span');
        s.className = accent ? 'mw acc' : 'mw';
        s.textContent = ch;
        frag.appendChild(s);
      });
      node.parentNode.replaceChild(frag, node);
    });
    return qsa('.mw', root);
  }

  /* ======================================================================
     2 · TOAST
     ====================================================================== */
  var toast = qs('#toast'), toastMsg = qs('#toastMsg'), toastT;
  function showToast(msg) {
    if (!toast || !toastMsg) return;
    toastMsg.textContent = msg;
    toast.classList.add('show');
    clearTimeout(toastT);
    toastT = setTimeout(function () { toast.classList.remove('show'); }, 2600);
  }

  /* ======================================================================
     3 · THEME (circular reveal)
     ====================================================================== */
  var themeBtn = qs('#themeBtn');
  function applyTheme(next) {
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('verbot-theme', next); } catch (e) {}
  }
  themeBtn.addEventListener('click', function (e) {
    var next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    beep(next === 'dark' ? 480 : 720, 0.1, 0.03);

    if (document.startViewTransition && !REDUCE) {
      var x = e.clientX || window.innerWidth / 2;
      var y = e.clientY || window.innerHeight / 2;
      var r = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
      var vt = document.startViewTransition(function () { applyTheme(next); });
      vt.ready.then(function () {
        document.documentElement.animate(
          { clipPath: ['circle(0px at ' + x + 'px ' + y + 'px)', 'circle(' + r + 'px at ' + x + 'px ' + y + 'px)'] },
          { duration: 720, easing: 'cubic-bezier(.4,0,.2,1)', pseudoElement: '::view-transition-new(root)' }
        );
      });
    } else {
      document.documentElement.classList.add('theme-fade');
      applyTheme(next);
      setTimeout(function () { document.documentElement.classList.remove('theme-fade'); }, 640);
    }
    if (hasST) setTimeout(function () { ScrollTrigger.refresh(); }, 760);
  });

  /* ======================================================================
     4 · CUSTOM CURSOR
     ====================================================================== */
  var ring = qs('#curRing'), dot = qs('#curDot'), curLabel = qs('#curLabel');
  if (FINE && !REDUCE) {
    document.body.classList.add('cur-on');
    var mx = window.innerWidth / 2, my = window.innerHeight / 2, rx = mx, ry = my, dx = mx, dy = my;
    window.addEventListener('mousemove', function (e) { mx = e.clientX; my = e.clientY; });
    (function loop() {
      rx += (mx - rx) * 0.14; ry += (my - ry) * 0.14;
      dx += (mx - dx) * 0.42; dy += (my - dy) * 0.42;
      ring.style.transform = 'translate(' + rx + 'px,' + ry + 'px)';
      dot.style.transform  = 'translate(' + dx + 'px,' + dy + 'px)';
      requestAnimationFrame(loop);
    })();
    document.addEventListener('mouseover', function (e) {
      var t = e.target.closest('[data-cursor],button,a,input,label');
      if (!t) { ring.classList.remove('is-hover', 'is-text'); return; }
      if (t.tagName === 'INPUT') { ring.classList.add('is-text'); ring.classList.remove('is-hover'); return; }
      ring.classList.remove('is-text');
      ring.classList.add('is-hover');
      curLabel.textContent = t.getAttribute('data-cursor') || 'click';
    });
    document.addEventListener('mousedown', function () { beep(520, 0.045, 0.018); });
    document.addEventListener('mouseleave', function () { document.body.classList.remove('cur-on'); });
    document.addEventListener('mouseenter', function () { document.body.classList.add('cur-on'); });
  }

  /* cursor-follow spotlight glow */
  var cspot = qs('#cursorSpot');
  if (cspot && FINE && !REDUCE) {
    window.addEventListener('mousemove', function (e) {
      cspot.style.transform = 'translate(' + e.clientX + 'px,' + e.clientY + 'px)';
    });
  }

  /* ======================================================================
     5 · LENIS + SCROLLTRIGGER
     ====================================================================== */
  var lenis = null;
  if (window.Lenis && !REDUCE && hasGSAP) {
    lenis = new Lenis({ duration: 1.05, smoothWheel: true, wheelMultiplier: 1, touchMultiplier: 1.7 });
    lenis.on('scroll', function () { if (hasST) ScrollTrigger.update(); });
    gsap.ticker.add(function (t) { lenis.raf(t * 1000); });
    gsap.ticker.lagSmoothing(0);
  }
  function scrollToEl(target) {
    var el = typeof target === 'string' ? qs(target) : target;
    if (!el) return;
    if (lenis) lenis.scrollTo(el, { offset: -70, duration: 1.2 });
    else el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  /* 宇宙大爆发浮层借道滚动锁（见 bang.js） */
  window.addEventListener('verbot:scroll-lock', function (e) {
    if (!lenis) return;
    if (e.detail && e.detail.locked) lenis.stop(); else lenis.start();
  });
  /* 详情面板的「去看看」：浮层收起后再由这里滚动，原生 scrollIntoView 会被 Lenis 拽回去 */
  window.addEventListener('verbot:scroll-to', function (e) {
    if (e.detail && e.detail.target) scrollToEl(e.detail.target);
  });
  document.addEventListener('click', function (e) {
    var a = e.target.closest('a[href^="#"]');
    if (!a || a.closest('.bang-detail')) return;
    var href = a.getAttribute('href');
    if (!href || href === '#') return;
    e.preventDefault();
    scrollToEl(href);
  });

  /* ======================================================================
     6 · PROGRESS + NAV + DOTS
     ====================================================================== */
  var progressEl = qs('#progress'), navEl = qs('#nav');
  if (hasST) {
    ScrollTrigger.create({
      start: 0, end: 'max',
      onUpdate: function (self) { progressEl.style.transform = 'scaleX(' + self.progress + ')'; }
    });
    ScrollTrigger.create({
      start: 'top -60',
      onToggle: function (self) { navEl.classList.toggle('is-stuck', self.isActive); }
    });
  }

  var SECTIONS = [
    ['#hero', '封面'], ['#starmap', '星图'], ['#highlights', '亮点'], ['#capabilities', '能力'],
    ['#manifesto', '理念'], ['#preview', '预览'], ['#stats', '数据'], ['#features', '特性'],
    ['#scenes', '场景'], ['#workflow', '工作流'], ['#say', '开口'], ['#voices', '评价'], ['#cta', '开始']
  ];
  var dotsEl = qs('#dots');
  SECTIONS.forEach(function (s) {
    if (!qs(s[0])) return;
    var b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('aria-label', s[1]);
    b.innerHTML = '<i></i><em>' + s[1] + '</em>';
    b.addEventListener('click', function () { scrollToEl(s[0]); });
    dotsEl.appendChild(b);
  });
  var dotBtns = qsa('button', dotsEl);
  if (hasST) {
    SECTIONS.forEach(function (s, i) {
      var el = qs(s[0]); if (!el || !dotBtns[i]) return;
      ScrollTrigger.create({
        trigger: el, start: 'top 55%', end: 'bottom 45%',
        onToggle: function (self) { if (self.isActive) dotBtns.forEach(function (b, j) { b.classList.toggle('is-on', j === i); }); }
      });
    });
  }

  /* ======================================================================
     7 · PRELOADER
     ====================================================================== */
  var pre = qs('#pre'), preCount = qs('#preCount'), preBar = qs('#preBar');
  var preDone = false;

  function finishPre() {
    if (preDone) return; preDone = true;
    if (!hasGSAP) { pre.style.display = 'none'; return; }
    var tl = gsap.timeline();
    tl.to('.pre-inner', { opacity: 0, y: -18, duration: .38, ease: 'power2.in' })
      .to('.pre-panel.top', { yPercent: -101, duration: .9, ease: 'power4.inOut' }, '-=.05')
      .to('.pre-panel.bot', { yPercent: 101, duration: .9, ease: 'power4.inOut' }, '<')
      .set(pre, { display: 'none' })
      .add(heroIntro, '-=.5')
      .add(function () {
        /* 幕布落定 —— 能力星图的首次自动爆发等这个信号（见 bang.js） */
        window.dispatchEvent(new CustomEvent('verbot:pre-done'));
      });
  }

  if (!hasGSAP) {
    pre.style.display = 'none';
  } else if (REDUCE) {
    pre.style.display = 'none';
    heroIntro();
  } else {
    var cnt = { v: 0 };
    gsap.to(cnt, {
      v: 100, duration: 1.7, ease: 'power2.inOut',
      onUpdate: function () {
        var v = Math.round(cnt.v);
        preCount.innerHTML = v + '<span>%</span>';
        preBar.style.width = v + '%';
      },
      onComplete: finishPre
    });
  }
  /* safety net: never leave the user stuck behind the curtain */
  setTimeout(function () { if (!preDone) finishPre(); }, 5200);

  /* ======================================================================
     8 · HERO INTRO + DEVICE
     ====================================================================== */
  var heroChars = [];
  var ht = qs('#heroTitle');
  if (ht) heroChars = splitChars(ht, 'ch');

  var heroPlayed = false;
  function heroIntro() {
    if (heroPlayed) return; heroPlayed = true;
    if (!hasGSAP || REDUCE) { startDevice(); return; }

    var tl = gsap.timeline({ defaults: { ease: 'power3.out' }, onComplete: startFloats });
    tl.from(heroChars, { yPercent: 112, opacity: 0, duration: 1.05, stagger: { each: .016 }, clearProps: 'transform' })
      .from('[data-hero="1"]', { opacity: 0, y: 16, duration: .6 }, '-=.85')
      .from('.hero-sub', { opacity: 0, y: 20, duration: .75 }, '-=.6')
      .from('.hero-cta', { opacity: 0, y: 20, duration: .75 }, '-=.6')
      .from('.hero-meta > div', { opacity: 0, y: 12, duration: .55, stagger: .07 }, '-=.6')
      .from('.device', { opacity: 0, y: 46, scale: .955, duration: 1.1 }, '-=1.15')
      .from('.device-badge', { opacity: 0, scale: .78, duration: .6, stagger: .12 }, '-=.7')
      .from('.scroll-hint', { opacity: 0, y: 12, duration: .6 }, '-=.55');
    tl.add(startDevice, '-=.9');
  }

  /* -- floating badges + idle device drift -- */
  function startFloats() {
    if (REDUCE) return;
    qsa('[data-float]').forEach(function (el, i) {
      gsap.to(el, { y: (i % 2 ? 12 : -14), duration: 3.2 + i * .6, yoyo: true, repeat: -1, ease: 'sine.inOut' });
    });
  }

  /* -- hero scroll choreography: browser window rise + copy parallax (晴空风格) -- */
  var heroEl = qs('#hero');
  if (heroEl && hasST && !REDUCE) {
    gsap.timeline({
      scrollTrigger: { trigger: heroEl, start: 'top top', end: 'bottom 35%', scrub: 1 }
    })
    .to('.hero-copy', { yPercent: -16, opacity: 0, ease: 'none' }, 0)
    .to('#device', { yPercent: -7, scale: 1.05, ease: 'none' }, 0)
    .to('.scroll-hint', { opacity: 0, ease: 'none' }, 0);
  }

  /* -- device tilt -- */
  var device = qs('#device'), deviceInner = qs('#deviceInner');
  if (device && deviceInner && FINE && !REDUCE) {
    device.addEventListener('mousemove', function (e) {
      var r = device.getBoundingClientRect();
      var px = (e.clientX - r.left) / r.width - .5;
      var py = (e.clientY - r.top) / r.height - .5;
      deviceInner.style.transform = 'rotateY(' + (px * 9).toFixed(2) + 'deg) rotateX(' + (-py * 9).toFixed(2) + 'deg)';
    });
    device.addEventListener('mouseleave', function () { deviceInner.style.transform = ''; });
  }

  /* -- device eq bars -- */
  var eqBox = qs('#deviceEq');
  if (eqBox) {
    var bars = '';
    for (var i = 0; i < 16; i++) {
      bars += '<i style="animation-delay:' + (i * .07).toFixed(2) + 's"></i>';
    }
    eqBox.innerHTML = bars;
  }
  var vizDots = qs('#vizDots');
  if (vizDots) {
    var d = '';
    for (var j = 0; j < 45; j++) {
      d += '<i style="animation-delay:' + ((j % 9) * .12 + Math.floor(j / 9) * .18).toFixed(2) + 's"></i>';
    }
    vizDots.innerHTML = d;
  }

  /* -- typewriter engine -- */
  function typewriter(el, lines, opt) {
    opt = opt || {};
    var speed = opt.speed || 42, hold = opt.hold || 2200, txt = document.createElement('span');
    el.insertBefore(txt, el.firstChild);
    var li = 0, ci = 0, dir = 1, t;
    function tick() {
      var line = lines[li];
      if (dir === 1) {
        ci++;
        txt.textContent = line.slice(0, ci);
        if (ci >= line.length) { dir = -1; t = setTimeout(tick, hold); return; }
        t = setTimeout(tick, speed + Math.random() * 46);
      } else {
        ci -= 2;
        if (ci <= 0) { ci = 0; txt.textContent = ''; dir = 1; li = (li + 1) % lines.length; t = setTimeout(tick, 420); return; }
        txt.textContent = line.slice(0, ci);
        t = setTimeout(tick, 18);
      }
    }
    t = setTimeout(tick, 900);
    return function () { clearTimeout(t); };
  }
  function startDevice() {
    var aiText = qs('#aiText');
    if (aiText) {
      typewriter(aiText.parentNode, [
        '已按优先级整理 128 封邮件，其中 12 封需要你亲自回复。',
        '摘要已生成，并按负责人自动指派完成。',
        '发现 3 个超期事项，已提醒相关同事。'
      ], { speed: 38, hold: 2000 });
    }
    var inbox = qs('#inboxDemo');
    if (inbox) {
      typewriter(inbox, [
        '▸ 分类完成 · 128 封',
        '▸ 摘要完成 · 平均 42 字',
        '▸ 已指派 · 3 位负责人'
      ], { speed: 60, hold: 1400 });
    }
  }

  /* ======================================================================
     9 · MARQUEES (velocity-reactive)
     ====================================================================== */
  var marquees = [];
  function initMarquee(el) {
    var inner = qs('.mq-inner', el);
    if (!inner || !hasGSAP) return;
    inner.innerHTML += inner.innerHTML;            /* duplicate for seamless loop */
    var speed = parseFloat(el.dataset.speed || 40);
    var dir = parseFloat(el.dataset.mq || 1);
    var w = inner.scrollWidth / 2;
    if (!w) return;

    gsap.set(inner, { x: dir > 0 ? 0 : -w });
    var tw = gsap.to(inner, {
      x: dir > 0 ? -w : 0,
      duration: w / speed,
      ease: 'none',
      repeat: -1
    });
    marquees.push(tw);
  }
  qsa('.mq[data-mq]').forEach(initMarquee);

  var scrollVel = 0;
  if (hasST) {
    ScrollTrigger.create({ start: 0, end: 'max', onUpdate: function (self) { scrollVel = self.getVelocity(); } });
  }
  if (hasGSAP && marquees.length) {
    gsap.ticker.add(function () {
      var boost = 1 + Math.min(Math.abs(scrollVel) / 1400, 2.6);
      scrollVel *= 0.9;
      marquees.forEach(function (tw) {
        tw.timeScale(tw.timeScale() + (boost - tw.timeScale()) * 0.12);
      });
    });
  }

  /* ======================================================================
     10 · HORIZONTAL CAPABILITIES
     ====================================================================== */
  var hTrack = qs('#hTrack'), hProgress = qs('#hProgress');
  if (hTrack && hasST && !REDUCE) {
    var dist = function () { return Math.max(0, hTrack.scrollWidth - window.innerWidth + 40); };
    gsap.to(hTrack, {
      x: function () { return -dist(); },
      ease: 'none',
      scrollTrigger: {
        trigger: '#capabilities',
        start: 'top top',
        end: function () { return '+=' + (dist() + window.innerHeight * .7); },
        scrub: 1,
        pin: true,
        anticipatePin: 1,
        invalidateOnRefresh: true,
        onUpdate: function (self) { if (hProgress) hProgress.style.transform = 'scaleX(' + self.progress + ')'; }
      }
    });
  }

  /* ======================================================================
     11 · MANIFESTO
     ====================================================================== */
  var mEl = qs('#manifestoText');
  if (mEl) {
    var words = splitWords(mEl);
    if (hasGSAP && !REDUCE) {
      gsap.to(words, {
        opacity: 1, ease: 'none', stagger: .5,
        scrollTrigger: { trigger: '#manifesto', start: 'top 78%', end: 'bottom 58%', scrub: true }
      });
    } else {
      words.forEach(function (w) { w.style.opacity = 1; });
    }
  }

  /* ======================================================================
     12 · REVEALS (.rv)
     ====================================================================== */
  if (hasST && !REDUCE) {
    ScrollTrigger.batch('.rv', {
      start: 'top 90%', once: true,
      onEnter: function (batch) {
        batch.forEach(function (el, i) {
          setTimeout(function () { el.classList.add('in'); }, i * 80);
        });
      }
    });
  } else {
    qsa('.rv').forEach(function (el) { el.classList.add('in'); });
  }

  /* ======================================================================
     13 · STATS
     ====================================================================== */
  function fmt(n, dec) {
    if (dec > 0) return n.toFixed(dec);
    return Math.round(n).toLocaleString('en-US');
  }
  qsa('[data-count]').forEach(function (el) {
    var to = parseFloat(el.dataset.count);
    var dec = parseInt(el.dataset.dec || '0', 10);
    var pre = el.dataset.prefix || '';
    var suf = el.dataset.suffix || '';
    if (!hasGSAP || REDUCE) { el.textContent = pre + fmt(to, dec) + suf; return; }
    ScrollTrigger.create({
      trigger: el, start: 'top 88%', once: true,
      onEnter: function () {
        var o = { v: 0 };
        gsap.to(o, {
          v: to, duration: 1.9, ease: 'power2.out',
          onUpdate: function () { el.textContent = pre + fmt(o.v, dec) + suf; }
        });
      }
    });
  });
  qsa('[data-line]').forEach(function (el) {
    var w = el.dataset.line + '%';
    if (!hasGSAP || REDUCE) { el.style.width = w; return; }
    ScrollTrigger.create({
      trigger: el, start: 'top 90%', once: true,
      onEnter: function () { gsap.to(el, { width: w, duration: 1.4, ease: 'power2.out' }); }
    });
  });

  /* ======================================================================
     14 · BENTO TILT + SPOTLIGHT
     ====================================================================== */
  qsa('[data-tilt]').forEach(function (card) {
    var spot = qs('.spot', card);
    if (FINE && !REDUCE) {
      card.addEventListener('mousemove', function (e) {
        var r = card.getBoundingClientRect();
        var px = (e.clientX - r.left) / r.width - .5;
        var py = (e.clientY - r.top) / r.height - .5;
        card.style.transform = 'perspective(950px) rotateY(' + (px * 7).toFixed(2) + 'deg) rotateX(' + (-py * 7).toFixed(2) + 'deg) translateY(-4px)';
        if (spot) spot.style.transform = 'translate(' + (e.clientX - r.left) + 'px,' + (e.clientY - r.top) + 'px)';
      });
      card.addEventListener('mouseleave', function () { card.style.transform = ''; });
    }
  });

  /* ======================================================================
     15 · FLOW (sticky steps)
     ====================================================================== */
  var flowSteps = qsa('.fstep'), flowPanels = qsa('.fpanel');
  function setStep(i) {
    flowSteps.forEach(function (s, j) { s.classList.toggle('is-on', j === i); });
    flowPanels.forEach(function (p, j) { p.classList.toggle('is-on', j === i); });
  }
  if (flowSteps.length && hasST) {
    ScrollTrigger.create({
      trigger: '#workflow', start: 'top top', end: 'bottom bottom',
      onUpdate: function (self) {
        var idx = Math.min(flowSteps.length - 1, Math.floor(self.progress * flowSteps.length));
        setStep(idx);
      }
    });
    flowSteps.forEach(function (s, i) {
      s.addEventListener('click', function () { setStep(i); });
    });
  }

  /* ======================================================================
     16 · VOICES
     ====================================================================== */
  var VOICES = [
    ['以前每周一早上要花两小时把散在五个工具里的进度对齐，现在打开 Verbot 就有现成的摘要。', '林可', '产品负责人 · Northwind'],
    ['自动化规则上线两周，重复工单的处理时间从 18 分钟降到 40 秒，团队终于能腾出手做正经事。', '陈舟', '客户成功总监 · Lumen Labs'],
    ['最打动我的是可审计。每条动作都有记录、可回滚，合规同事第一次没有反对意见。', '苏芮', '工程 VP · Vertex'],
    ['我们把周报完全交出去了。不是减少工作量，是那件事本身消失了。', '郑一鸣', '运营负责人 · Orbital'],
    ['从试用到跑顺只用了三天，迁移成本几乎为零，这在桌面 AI 工具里非常少见。', '何雨', 'CTO · Pinewood'],
    ['多 Agent 并行帮我把整理、分析、搜索分给不同助手，一屏就把进度看完了。', '马骏', '交付总监 · Helios']
  ];
  function voiceCard(v) {
    var stars = '';
    for (var i = 0; i < 5; i++) stars += '<svg viewBox="0 0 24 24" fill="currentColor"><path d="m12 2 3 6.3 6.9 1-5 4.9 1.2 6.8L12 17.8 5.9 21l1.2-6.8-5-4.9 6.9-1z"/></svg>';
    return '<article class="vcard"><div class="vstars">' + stars + '</div><p>' + v[0] + '</p>' +
           '<div class="who"><span class="av"></span><span><b>' + v[1] + '</b><small>' + v[2] + '</small></span></div></article>';
  }
  var row1 = qs('#voiceRow1'), row2 = qs('#voiceRow2');
  if (row1 && row2) {
    var h1 = '', h2 = '';
    VOICES.forEach(function (v, i) {
      if (i % 2) { h2 += voiceCard(v); } else { h1 += voiceCard(v); }
    });
    row1.innerHTML = h1; row2.innerHTML = h2;
    initMarquee(row1.parentNode);
    initMarquee(row2.parentNode);
  }

  /* ======================================================================
     17 · MAGNETIC BUTTONS + RIPPLE
     ====================================================================== */
  qsa('.btn').forEach(function (btn) {
    if (FINE && !REDUCE) {
      btn.addEventListener('mousemove', function (e) {
        var r = btn.getBoundingClientRect();
        var x = e.clientX - r.left - r.width / 2;
        var y = e.clientY - r.top - r.height / 2;
        btn.style.transform = 'translate(' + (x * .16).toFixed(1) + 'px,' + (y * .26).toFixed(1) + 'px)';
      });
      btn.addEventListener('mouseleave', function () { btn.style.transform = ''; });
    }
    btn.addEventListener('click', function (e) {
      var r = btn.getBoundingClientRect();
      var s = document.createElement('span');
      s.className = 'ripple';
      var size = Math.max(r.width, r.height);
      s.style.width = s.style.height = size + 'px';
      s.style.left = (e.clientX - r.left - size / 2) + 'px';
      s.style.top = (e.clientY - r.top - size / 2) + 'px';
      btn.appendChild(s);
      setTimeout(function () { s.remove(); }, 720);
      beep(760, 0.055, 0.022);
    });
  });

  /* ======================================================================
     18 · AUTH OVERLAY
     ====================================================================== */
  var auth = qs('#auth');
  var aViews = qs('#aViews');
  var aTabs = qs('#authTabs');
  var authTitle = qs('#authTitle'), authSub = qs('#authSub');
  var authFoot = qs('#authFoot'), authFoot2 = qs('#authFoot2');
  var aCurrent = 'login', aBusy = false;

  var ACOPY = {
    login:    ['欢迎回来', '登录你的账号，继续未完成的工作'],
    register: ['创建账号', '只需 30 秒，开启你的 Verbot 之旅']
  };
  function aPanel(n) { return qs('[data-aview="' + n + '"]', aViews); }

  function aRunStagger(view) {
    qsa('.stg', view).forEach(function (el) {
      var d = parseFloat((el.style.getPropertyValue('--sd') || '0').replace('s', '')) || 0;
      el.style.transitionDelay = d + 's';
    });
    setTimeout(function () { view.classList.add('is-in'); }, 40);
    setTimeout(function () { qsa('.stg', view).forEach(function (el) { el.style.transitionDelay = ''; }); }, 900);
  }

  function aSwitch(name) {
    if (aBusy || name === aCurrent) return;
    aBusy = true;
    var from = aPanel(aCurrent), to = aPanel(name);

    aViews.style.height = from.offsetHeight + 'px';
    from.classList.add('leaving');
    to.hidden = false;
    to.classList.remove('is-in');
    to.style.position = 'absolute'; to.style.top = '0'; to.style.left = '0'; to.style.width = '100%';
    to.style.opacity = '0'; to.style.transform = 'translateY(12px)';

    requestAnimationFrame(function () {
      var target = to.offsetHeight;
      requestAnimationFrame(function () { aViews.style.height = target + 'px'; });
      to.style.position = ''; to.style.top = ''; to.style.left = ''; to.style.width = '';
      to.style.opacity = '1'; to.style.transform = 'translateY(0)';
      aRunStagger(to);
      setTimeout(function () {
        from.classList.remove('leaving'); from.hidden = true;
        from.style.opacity = ''; from.style.transform = '';
        aViews.style.height = ''; aBusy = false;
      }, 480);
    });

    aCurrent = name;
    aTabs.dataset.active = name;
    qsa('.auth-tab', aTabs).forEach(function (t) {
      var on = t.dataset.atab === name;
      t.classList.toggle('is-active', on);
    });
    authTitle.textContent = ACOPY[name][0];
    authSub.textContent = ACOPY[name][1];
    beep(680, 0.06, 0.022);
  }

  function openAuth(mode) {
    auth.classList.add('is-open');
    auth.setAttribute('aria-hidden', 'false');
    document.body.classList.add('is-locked');
    if (lenis) lenis.stop();
    beep(700, 0.08, 0.025);
    if (mode && mode !== aCurrent) setTimeout(function () { aSwitch(mode); }, 220);
    if (hasGSAP && !REDUCE) {
      gsap.fromTo('.auth-card', { y: 30, opacity: 0 }, { y: 0, opacity: 1, duration: .8, ease: 'power3.out', delay: .12 });
    }
  }
  function closeAuth() {
    auth.classList.remove('is-open');
    auth.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('is-locked');
    if (lenis) lenis.start();
  }

  document.addEventListener('click', function (e) {
    var openBtn = e.target.closest('[data-auth]');
    if (openBtn) { openAuth(openBtn.dataset.auth); return; }
    var sw = e.target.closest('[data-aswitch]');
    if (sw) { aSwitch(sw.dataset.aswitch); return; }
    var tab = e.target.closest('.auth-tab');
    if (tab) { aSwitch(tab.dataset.atab); return; }
    var eye = e.target.closest('[data-eye]');
    if (eye) {
      var input = document.getElementById(eye.dataset.eye);
      var show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      eye.style.color = show ? 'var(--brand-500)' : '';
      return;
    }
  });
  var authClose = qs('#authClose');
  if (authClose) authClose.addEventListener('click', closeAuth);
  if (auth) {
    auth.addEventListener('click', function (e) { if (e.target === auth) closeAuth(); });
  }
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && auth && auth.classList.contains('is-open')) closeAuth(); });

  /* password strength */
  var rgPwd = qs('#rg-pwd'), rgBars = qs('#rgBars'), rgST = qs('#rgStrengthText');
  var SLABEL = ['强度：等待输入', '强度：偏弱', '强度：一般', '强度：较强', '强度：非常安全'];
  var SCOLOR = ['var(--line)', '#ef4444', '#f59e0b', '#22c55e', 'var(--brand-500)'];
  if (rgPwd) {
    rgPwd.addEventListener('input', function () {
      var v = rgPwd.value, s = 0;
      if (v.length >= 8) s++;
      if (/[a-zA-Z]/.test(v) && /\d/.test(v)) s++;
      if (/[^a-zA-Z0-9]/.test(v)) s++;
      if (v.length >= 12) s++;
      if (!v) s = 0;
      rgST.textContent = SLABEL[s];
      qsa('i', rgBars).forEach(function (b, i) { b.style.background = i < s ? SCOLOR[s] : 'var(--line)'; });
      if (s >= 3) beep(920, 0.045, 0.018);
    });
  }

  /* submit */
  if (aViews) aViews.addEventListener('click', function (e) {
    var btn = e.target.closest('[data-asubmit]');
    if (!btn) return;
    var mode = btn.dataset.asubmit;
    var view = aPanel(mode);
    var inputs = qsa('input[type="text"],input[type="email"],input[type="password"]', view);
    var ok = true, first = null;
    inputs.forEach(function (i) {
      if (!i.value.trim()) {
        i.style.borderColor = '#ef4444';
        if (hasGSAP) gsap.fromTo(i, { x: -8 }, { x: 0, duration: .42, ease: 'elastic.out(1,.45)' });
        ok = false; first = first || i;
      } else i.style.borderColor = '';
    });
    if (!ok) { showToast('请先补全必填项'); if (first) first.focus(); beep(300, 0.12, 0.028); return; }
    if (mode === 'register' && !qs('#rgAgree').checked) { showToast('请先勾选并同意服务条款'); beep(300, 0.12, 0.028); return; }
    if (btn.classList.contains('is-loading') || btn.classList.contains('is-done')) return;

    btn.classList.add('is-loading');
    beep(560, 0.07, 0.022);
    setTimeout(function () {
      btn.classList.remove('is-loading');
      btn.classList.add('is-done');
      beep(1040, 0.16, 0.032);
      showToast(mode === 'login' ? '登录成功，正在进入工作台…' : '账号创建成功，欢迎加入 Verbot');
      setTimeout(function () { btn.classList.remove('is-done'); }, 2300);
    }, 1300);
  });

  /* demo button */
  var demoBtn = qs('#demoBtn');
  if (demoBtn) demoBtn.addEventListener('click', function () {
    scrollToEl('#capabilities');
    showToast('演示模式：带你横向看一遍核心能力');
  });

  /* ======================================================================
     19 · CTA TITLE SPLIT
     ====================================================================== */
  var ctaTitle = qs('#ctaTitle');
  if (ctaTitle && hasGSAP && !REDUCE) {
    var cch = splitChars(ctaTitle, 'ch');
    gsap.from(cch, {
      yPercent: 105, opacity: 0, duration: .9, stagger: { each: .02 }, ease: 'power3.out', clearProps: 'transform',
      scrollTrigger: { trigger: '#cta', start: 'top 72%', once: true }
    });
  }

  /* ======================================================================
     20 · 怎么开口 —— 点击起手式，看真实的一条链路
     ====================================================================== */
  var sayChips = qs('#sayChips'), sayBody = qs('#sayBody'),
      sayType = qs('#sayType'), sayMode = qs('#sayMode'), sayKeys = qs('#sayKeys');

  /* 起手式与工具名 / 状态名 / 提示语均取自产品实现 */
  var SAYS = [
    {
      q: '读一下工作区里的文件', mode: 'goal 自主完成',
      rows: [
        { k: 'think', t: '已深度思考（用时 3 秒）', s: '先摸清有哪些文件，再决定读几页' },
        { k: 'tool', t: '⌁ file_search', s: '工作区 · *.pdf', st: 'done', ms: '0.4s' },
        { k: 'tool', t: '⌁ file_read', s: '按页读取 12 个文件', st: 'done', ms: '1.8s' },
        { k: 'msg', t: '工作区里有 12 个 PDF，分三类：合同 5 份、说明书 4 份、发票 3 份。要我按哪一类整理？' }
      ]
    },
    {
      q: '整理桌面 PDF，按日期归档', mode: 'plan 计划优先',
      rows: [
        { k: 'think', t: '已深度思考（用时 5 秒）', s: '要移动文件，先出计划等你确认' },
        { k: 'plan', t: '计划确认 · 任务 № 24', s: '执行步骤 / 5 步' },
        { k: 'msg', t: '确认即开始执行；执行中仍可随时停止。' },
        { k: 'tool', t: '⌁ file_write', s: '归档 12 个文件 → 桌面/2026-10/', st: 'done', ms: '2.1s' }
      ]
    },
    {
      q: '看一下当前的资源占用', mode: 'goal 自主完成',
      rows: [
        { k: 'tool', t: '⌁ system_monitor', s: 'metric = cpu / memory / process', st: 'done', ms: '0.2s' },
        { k: 'msg', t: 'CPU 37%，内存 11.2 / 16 GB，占得最多的是浏览器（2.4 GB）。没有异常进程。' },
        { k: 'note', t: '只读采集，不会终止或修改任何进程' }
      ]
    },
    {
      q: '搜索今天的 AI 新闻', mode: 'goal 自主完成',
      rows: [
        { k: 'tool', t: '⌁ web_search', s: 'query = 今日 AI 要闻', st: 'done', ms: '1.1s' },
        { k: 'tool', t: '⌁ web_scrape', s: '白名单内 3 个来源', st: 'done', ms: '2.6s' },
        { k: 'msg', t: '挑了 3 条：模型发布、监管进展、一笔融资。要我把哪一条读薄成摘要？' }
      ]
    },
    {
      q: '删掉工作区外面那个文件夹', mode: 'plan 计划优先',
      rows: [
        { k: 'tool', t: '⌁ file_write', s: '目标在授权工作区之外', st: 'error', ms: '0.0s' },
        { k: 'guard', t: 'SandboxGuard 拦截 · 路径白名单校验未通过', s: '越界访问 · 已拒绝' },
        { k: 'msg', t: '那个位置不在你授权的工作区里，我不动它。确实要处理的话，先把目录加进工作区。' }
      ]
    }
  ];
  var SAYKEYS = [
    ['Ctrl / ⌘ + K', '命令面板：任务、智能体、产出、页面一处搜'],
    ['Ctrl + Enter', '发送指令'],
    ['/plan /goal', '切换「先出计划」与「自主完成」'],
    ['/workspace', '就地更换授权工作区'],
    ['@', '引用产出或技能'],
    ['按住语音球', '说话 → 松开发送 → 结果播报回来']
  ];

  function mk(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }

  function sayRow(r) {
    if (r.k === 'you') {
      var y = mk('div', 'st-you');
      y.appendChild(mk('span', 'who', '你'));
      y.appendChild(mk('p', null, r.t));
      return y;
    }
    if (r.k === 'msg') {
      var m = mk('div', 'st-msg');
      m.appendChild(mk('span', 'who', 'Agent'));
      m.appendChild(mk('p', null, r.t));
      return m;
    }
    if (r.k === 'think') {
      var th = mk('div', 'st-think');
      th.appendChild(mk('b', null, r.t));
      if (r.s) th.appendChild(mk('small', null, r.s));
      return th;
    }
    if (r.k === 'tool') {
      var tc = mk('div', 'st-tool');
      var head = mk('div', 'th');
      head.appendChild(mk('b', null, r.t));
      head.appendChild(mk('span', 'tg', r.s));
      head.appendChild(mk('i', 'st ' + r.st, r.st));
      head.appendChild(mk('em', 'ms', r.ms));
      tc.appendChild(head);
      var pg = mk('div', 'pg');
      pg.appendChild(mk('i', null, null));
      pg.firstChild.style.width = r.st === 'error' ? '22%' : '100%';
      tc.appendChild(pg);
      return tc;
    }
    if (r.k === 'plan') {
      var pl = mk('div', 'st-plan');
      pl.appendChild(mk('b', null, r.t));
      pl.appendChild(mk('span', 'steps', r.s));
      var act = mk('div', 'acts');
      act.appendChild(mk('button', 'no', '取消计划'));
      act.appendChild(mk('button', 'go', '确认执行'));
      pl.appendChild(act);
      return pl;
    }
    var g = mk('div', 'st-' + (r.k === 'guard' ? 'guard' : 'note'));
    g.appendChild(mk('b', null, r.t));
    if (r.s) g.appendChild(mk('span', null, r.s));
    return g;
  }

  var sayTok = 0;
  function playSay(n) {
    var d = SAYS[n];
    var tok = ++sayTok;
    qsa('button', sayChips).forEach(function (c, i) {
      c.classList.toggle('is-on', i === n);
      c.setAttribute('aria-selected', i === n ? 'true' : 'false');
    });
    sayMode.textContent = d.mode;
    sayMode.classList.toggle('plan', d.mode.indexOf('plan') === 0);
    sayBody.textContent = '';
    sayType.textContent = '';

    function dumpRows() {
      d.rows.forEach(function (r) { sayBody.appendChild(sayRow(r)); });
    }
    if (REDUCE) { sayType.textContent = d.q; dumpRows(); return; }

    var k = 0;
    (function typeIn() {
      if (tok !== sayTok) return;
      sayType.textContent = d.q.slice(0, ++k);
      if (k < d.q.length) { setTimeout(typeIn, 36); return; }
      setTimeout(function () {
        if (tok !== sayTok) return;
        sayType.textContent = '';
        sayBody.appendChild(sayRow({ k: 'you', t: d.q }));
        var i = 0;
        (function next() {
          if (tok !== sayTok) return;
          if (i >= d.rows.length) return;
          sayBody.appendChild(sayRow(d.rows[i++]));
          beep(660, 0.03, 0.012);
          setTimeout(next, 560);
        })();
      }, 420);
    })();
  }

  if (sayChips && sayBody) {
    SAYS.forEach(function (d, i) {
      var b = mk('button', 'say-chip');
      b.type = 'button';
      b.setAttribute('role', 'tab');
      b.appendChild(mk('span', 'q', '「' + d.q + '」'));
      b.appendChild(mk('small', null, d.mode));
      b.addEventListener('click', function () { playSay(i); });
      sayChips.appendChild(b);
    });

    if (sayKeys) {
      SAYKEYS.forEach(function (kv) {
        var e = mk('div', 'sk');
        e.appendChild(mk('kbd', null, kv[0]));
        e.appendChild(mk('span', null, kv[1]));
        sayKeys.appendChild(e);
      });
    }

    var sayPlayed = false;
    if (hasST) {
      ScrollTrigger.create({
        trigger: '#say', start: 'top 62%', once: true,
        onEnter: function () { if (!sayPlayed) { sayPlayed = true; playSay(0); } }
      });
    }
    /* 没滚到也先备好第一屏，不留空框 */
    setTimeout(function () { if (!sayPlayed) { sayPlayed = true; playSay(0); } }, 2600);
  }

  /* ======================================================================
     21 · REFRESH
     ====================================================================== */
  window.addEventListener('load', function () {
    if (hasST) ScrollTrigger.refresh();
  });
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(function () { if (hasST) ScrollTrigger.refresh(); });
  }
  setTimeout(function () { if (hasST) ScrollTrigger.refresh(); }, 1200);
})();

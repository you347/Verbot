/* ==========================================================================
   VERBOT · login.js  (self-contained, no dependency on app.js)
   Theme (circular reveal) · custom cursor + spotlight · tab/method switching ·
   send-code countdown · password strength · validation · submit loading→done ·
   eye toggle · magnetic + ripple · story rotator · toast
   ========================================================================== */
(function () {
  'use strict';

  var qs  = function (s, c) { return (c || document).querySelector(s); };
  var qsa = function (s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); };
  var REDUCE = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var FINE   = window.matchMedia && window.matchMedia('(hover:hover) and (pointer:fine)').matches;

  /* ---------- Toast ---------- */
  var toastEl = qs('#lpToast'), toastT;
  function toast(msg) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.classList.add('show');
    clearTimeout(toastT);
    toastT = setTimeout(function () { toastEl.classList.remove('show'); }, 2800);
  }

  function shake(el) {
    if (!el || !el.animate) return;
    el.animate(
      [{ transform: 'translateX(0)' }, { transform: 'translateX(-7px)' },
       { transform: 'translateX(7px)' }, { transform: 'translateX(-4px)' },
       { transform: 'translateX(0)' }],
      { duration: 360, easing: 'ease-in-out' }
    );
  }

  /* ---------- Validators ---------- */
  function val(id) { var el = qs('#' + id); return el ? el.value.trim() : ''; }
  function isPhone(v) { return /^1[3-9]\d{9}$/.test(v); }
  function isEmail(v) { return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v); }
  function isCode(v) { return /^\d{6}$/.test(v); }

  /* ======================================================================
     THEME (circular reveal, mirrors app.js)
     ====================================================================== */
  var themeBtn = qs('#themeBtn');
  function applyTheme(n) {
    document.documentElement.setAttribute('data-theme', n);
    try { localStorage.setItem('verbot-theme', n); } catch (e) {}
  }
  if (themeBtn) {
    themeBtn.addEventListener('click', function (e) {
      var next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      var x = (e && e.clientX) || window.innerWidth / 2;
      var y = (e && e.clientY) || window.innerHeight / 2;
      if (document.startViewTransition && !REDUCE) {
        var r = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
        var vt = document.startViewTransition(function () { applyTheme(next); });
        if (vt.ready) vt.ready.then(function () {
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
    });
  }

  /* ======================================================================
     CUSTOM CURSOR + SPOTLIGHT
     ====================================================================== */
  var ring = qs('#curRing'), dot = qs('#curDot'),
      spot = qs('#cursorSpot'), cLabel = qs('#curLabel');
  if (FINE && !REDUCE && ring && dot) {
    document.body.classList.add('cur-on');
    var mx = window.innerWidth / 2, my = window.innerHeight / 2,
        rx = mx, ry = my, dx = mx, dy = my;
    window.addEventListener('mousemove', function (e) { mx = e.clientX; my = e.clientY; });
    (function loop() {
      rx += (mx - rx) * 0.15; ry += (my - ry) * 0.15;
      dx += (mx - dx) * 0.42; dy += (my - dy) * 0.42;
      ring.style.transform = 'translate(' + rx + 'px,' + ry + 'px)';
      dot.style.transform  = 'translate(' + dx + 'px,' + dy + 'px)';
      if (spot) spot.style.transform = 'translate(' + mx + 'px,' + my + 'px)';
      requestAnimationFrame(loop);
    })();
    document.addEventListener('mouseover', function (e) {
      var t = e.target.closest('[data-cursor],button,a,input,label');
      if (!t) { ring.classList.remove('is-hover', 'is-text'); return; }
      if (t.tagName === 'INPUT') { ring.classList.add('is-text'); ring.classList.remove('is-hover'); return; }
      ring.classList.remove('is-text'); ring.classList.add('is-hover');
      if (cLabel) cLabel.textContent = t.getAttribute('data-cursor') || 'click';
    });
    document.addEventListener('mouseleave', function () { document.body.classList.remove('cur-on'); });
    document.addEventListener('mouseenter', function () { document.body.classList.add('cur-on'); });
  }

  /* ======================================================================
     VIEW SWITCHING (login / register / forgot)
     ====================================================================== */
  var lpViews = qs('#lpViews'), lpTabs = qs('#lpTabs'),
      lpTitle = qs('#lpTitle'), lpSub = qs('#lpSub');
  var views = {
    login:    qs('[data-view="login"]'),
    register: qs('[data-view="register"]'),
    forgot:   qs('[data-view="forgot"]')
  };
  var currentView = 'login', htT;

  var TITLES = { login: '欢迎回来', register: '创建你的 Verbot 账号', forgot: '重置你的密码' };
  var SUBS = {
    login:    '登录你的账号，继续未完成的工作',
    register: '手机号必填，邮箱可选 —— 绑定后即刻指挥你的 Agent 集群',
    forgot:   '通过已注册的手机号 + 验证码，设置新密码'
  };

  function updateChrome(name) {
    if (lpTitle) lpTitle.textContent = TITLES[name] || '';
    if (lpSub)   lpSub.textContent   = SUBS[name] || '';
    var onTab = name === 'register' ? 'register' : 'login';
    if (lpTabs) lpTabs.setAttribute('data-on', onTab);
    qsa('.lp-tab').forEach(function (t) {
      t.classList.toggle('on', t.getAttribute('data-tab') === onTab);
    });
  }

  function showView(name) {
    var next = views[name];
    if (!next || currentView === name) return;
    var startH = lpViews ? lpViews.offsetHeight : 0;
    if (lpViews) lpViews.style.height = startH + 'px';
    Object.keys(views).forEach(function (k) { if (views[k]) views[k].hidden = (k !== name); });
    updateChrome(name);
    var endH = next.offsetHeight;
    if (lpViews) {
      void lpViews.offsetWidth;
      lpViews.style.height = endH + 'px';
      clearTimeout(htT);
      htT = setTimeout(function () { lpViews.style.height = ''; }, 480);
    }
    next.classList.remove('in'); void next.offsetWidth; next.classList.add('in');
    currentView = name;
  }

  qsa('.lp-tab').forEach(function (t) {
    t.addEventListener('click', function () { showView(t.getAttribute('data-tab')); });
  });
  qsa('[data-aswitch]').forEach(function (b) {
    b.addEventListener('click', function (e) { e.preventDefault(); showView(b.getAttribute('data-aswitch')); });
  });

  /* ---------- Login method switching ---------- */
  var loginView = views.login;
  function setMethod(m) {
    if (!loginView) return;
    qsa('.lp-method', loginView).forEach(function (x) { x.classList.toggle('on', x.getAttribute('data-m') === m); });
    qsa('form[data-form]', loginView).forEach(function (f) {
      var k = f.getAttribute('data-form');
      if (k === 'pwd' || k === 'phone' || k === 'email') f.hidden = (k !== m);
    });
    if (lpViews) lpViews.style.height = '';
  }
  qsa('.lp-method', loginView).forEach(function (m) {
    m.addEventListener('click', function () { setMethod(m.getAttribute('data-m')); });
  });

  /* ---------- Send-code countdown ---------- */
  var timers = {};
  function startCountdown(btn) {
    if (timers[btn.id || btn.getAttribute('data-send')]) return;
    var key = btn.id || ('cd_' + Math.random());
    var t = 60;
    btn.disabled = true;
    btn.textContent = t + 's 后重试';
    timers[key] = setInterval(function () {
      t--;
      if (t <= 0) { clearInterval(timers[key]); delete timers[key]; btn.disabled = false; btn.textContent = '发送验证码'; }
      else { btn.textContent = t + 's 后重试'; }
    }, 1000);
  }
  qsa('.lp-send').forEach(function (btn) {
    btn.addEventListener('click', function () {
      if (btn.disabled) return;
      var type = btn.getAttribute('data-send');
      var field = btn.closest('.fld');
      var input = field ? field.querySelector('input') : null;
      if (!input) return;
      var v = input.value.trim();
      if (type === 'phone' && !isPhone(v)) { toast('请输入正确的手机号'); shake(field); return; }
      if (type === 'email' && !isEmail(v)) { toast('请输入正确的邮箱'); shake(field); return; }
      startCountdown(btn);
      toast('验证码已发送（演示：任意 6 位即可）');
    });
  });

  /* ---------- Register: optional email reveals its code field ---------- */
  var rgEmail = qs('#rg_email'), rgSendEmail = qs('#rg_send_email'), rgEmailBox = qs('#rg_email_code_box');
  if (rgEmail && rgSendEmail) {
    rgEmail.addEventListener('input', function () {
      var ok = isEmail(rgEmail.value.trim());
      rgSendEmail.disabled = !ok;
      if (rgEmailBox) rgEmailBox.hidden = !ok;
      if (lpViews) lpViews.style.height = '';
    });
  }

  /* ---------- Password strength ---------- */
  var rgPwd = qs('#rg_pwd'), rgBars = qs('#rg_bars'), rgStr = qs('#rg_strength');
  var STR_COLORS = ['#ef4444', '#f59e0b', '#84cc16', '#22c55e'];
  var STR_TEXT   = ['等待输入', '弱', '中', '强', '很强'];
  function score(pw) {
    var s = 0;
    if (pw.length >= 8) s++;
    if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) s++;
    if (/\d/.test(pw)) s++;
    if (/[^A-Za-z0-9]/.test(pw)) s++;
    return s;
  }
  function updateStrength() {
    if (!rgBars) return;
    var s = rgPwd && rgPwd.value ? score(rgPwd.value) : 0;
    qsa('i', rgBars).forEach(function (b, i) {
      b.style.background = (i < s) ? (STR_COLORS[s - 1] || '#22c55e') : 'var(--line)';
    });
    if (rgStr) {
      rgStr.textContent = '强度：' + (STR_TEXT[s] || '等待输入');
      rgStr.style.color = s ? (STR_COLORS[s - 1] || '#22c55e') : 'var(--muted)';
    }
  }
  if (rgPwd) rgPwd.addEventListener('input', updateStrength);

  /* ---------- Eye toggle ---------- */
  var EYE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  var EYEOFF = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>';
  qsa('[data-eye]').forEach(function (b) {
    b.addEventListener('click', function () {
      var inp = qs('#' + b.getAttribute('data-eye'));
      if (!inp) return;
      var open = inp.type === 'text';
      inp.type = open ? 'password' : 'text';
      b.innerHTML = open ? EYE : EYEOFF;
    });
  });

  /* ---------- Social (demo) ---------- */
  qsa('.auth-soc button').forEach(function (b) {
    b.addEventListener('click', function () { toast('第三方登录为演示入口，未接入真实服务'); });
  });

  /* ======================================================================
     MAGNETIC BUTTONS + RIPPLE
     ====================================================================== */
  if (FINE && !REDUCE) {
    qsa('.auth-submit, .auth-soc button').forEach(function (btn) {
      btn.addEventListener('mousemove', function (e) {
        var r = btn.getBoundingClientRect();
        var x = e.clientX - r.left - r.width / 2;
        var y = e.clientY - r.top - r.height / 2;
        btn.style.transform = 'translate(' + (x * 0.16).toFixed(1) + 'px,' + (y * 0.26).toFixed(1) + 'px)';
      });
      btn.addEventListener('mouseleave', function () { btn.style.transform = ''; });
    });
  }
  function ripple(btn, e) {
    var r = btn.getBoundingClientRect();
    var s = Math.max(r.width, r.height);
    var sp = document.createElement('span');
    sp.className = 'ripple';
    sp.style.width = sp.style.height = s + 'px';
    sp.style.left = (e.clientX - r.left - s / 2) + 'px';
    sp.style.top = (e.clientY - r.top - s / 2) + 'px';
    btn.appendChild(sp);
    setTimeout(function () { sp.remove(); }, 720);
  }
  qsa('.auth-submit, .auth-soc button, .lp-send').forEach(function (btn) {
    btn.addEventListener('click', function (e) { ripple(btn, e); });
  });

  /* ---------- Story rotator (brand panel) ---------- */
  var stories = qsa('.lp-story');
  if (stories.length && !REDUCE) {
    var si = 0;
    stories[0].classList.add('is-on');
    setInterval(function () {
      stories[si].classList.remove('is-on');
      si = (si + 1) % stories.length;
      stories[si].classList.add('is-on');
    }, 2600);
  }

  /* ======================================================================
     SUBMIT HANDLING
     ====================================================================== */
  function onSuccess(kind) {
    if (kind === 'register') {
      toast('注册成功！正在跳转到登录…');
      setTimeout(function () { showView('login'); setMethod('pwd'); }, 650);
    } else if (kind === 'forgot') {
      toast('密码已重置，请用新密码登录');
      setTimeout(function () { showView('login'); setMethod('pwd'); }, 650);
    } else {
      toast('登录成功（演示环境，未连接真实服务）');
    }
  }

  function handleSubmit(form) {
    var kind = form.getAttribute('data-form');
    var ok = true, msg = '';
    if (kind === 'pwd') {
      if (!val('lp_user')) { ok = false; msg = '请输入用户名 / 手机号 / 邮箱'; }
      else if (!val('lp_pwd')) { ok = false; msg = '请输入登录密码'; }
    } else if (kind === 'phone') {
      if (!isPhone(val('lp_phone'))) { ok = false; msg = '手机号格式不正确'; }
      else if (!isCode(val('lp_phone_code'))) { ok = false; msg = '请输入 6 位验证码'; }
    } else if (kind === 'email') {
      if (!isEmail(val('lp_email'))) { ok = false; msg = '邮箱格式不正确'; }
      else if (!isCode(val('lp_email_code'))) { ok = false; msg = '请输入 6 位验证码'; }
    } else if (kind === 'register') {
      if (!isPhone(val('rg_phone'))) { ok = false; msg = '请输入正确的手机号'; }
      else if (!isCode(val('rg_phone_code'))) { ok = false; msg = '请输入手机 6 位验证码'; }
      else if (val('rg_email') && !isEmail(val('rg_email'))) { ok = false; msg = '邮箱格式不正确'; }
      else if (!val('rg_name')) { ok = false; msg = '请填写昵称'; }
      else if (val('rg_pwd').length < 8) { ok = false; msg = '密码至少 8 位'; }
      else if (val('rg_pwd') !== val('rg_pwd2')) { ok = false; msg = '两次输入的密码不一致'; }
      else if (!qs('#rg_agree').checked) { ok = false; msg = '请先阅读并同意服务条款'; }
    } else if (kind === 'forgot') {
      if (!isPhone(val('fp_phone'))) { ok = false; msg = '请输入正确的手机号'; }
      else if (!isCode(val('fp_code'))) { ok = false; msg = '请输入 6 位验证码'; }
      else if (val('fp_pwd').length < 8) { ok = false; msg = '新密码至少 8 位'; }
    }
    if (!ok) { toast(msg); return; }

    var btn = form.querySelector('[data-asubmit]');
    if (!btn) return;
    btn.classList.add('is-loading');
    btn.disabled = true;
    setTimeout(function () {
      btn.classList.remove('is-loading');
      btn.classList.add('is-done');
      setTimeout(function () {
        btn.classList.remove('is-done');
        btn.disabled = false;
        onSuccess(kind);
      }, 760);
    }, 1400);
  }

  qsa('#lpViews form').forEach(function (form) {
    form.addEventListener('submit', function (e) { e.preventDefault(); handleSubmit(form); });
    form.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { cancelable: true })); }
    });
  });

  /* ---------- Init ---------- */
  // associate labels with inputs (a11y): clicking the label focuses the field
  qsa('.fld').forEach(function (f) {
    var i = f.querySelector('input'), l = f.querySelector('label');
    if (i && l && i.id) { try { l.setAttribute('for', i.id); } catch (e) {} }
  });
  updateChrome('login');
  if (lpViews) lpViews.style.height = '';
  try {
    var mode = new URLSearchParams(location.search).get('mode');
    if (mode === 'register' || mode === 'forgot') showView(mode);
  } catch (e) {}
})();

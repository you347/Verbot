const fs = require('fs');
let h = fs.readFileSync('dist/aurora.html', 'utf8');

const dbg = `
<script>
window.__log = [];
window.addEventListener('error', function (e) { window.__log.push('ERR:' + e.message + '@' + e.lineno); });
window.addEventListener('unhandledrejection', function (e) { window.__log.push('REJ:' + e.reason); });
setTimeout(function () {
  try {
    var q = function (s) { return document.querySelector(s); };
    var sub = q('.hero-sub'), pre = q('#pre'), hero = q('.hero'), grid = q('.hero-grid');
    var d = document.createElement('div');
    d.id = '__diag';
    d.textContent = [
      'gsap=' + (typeof gsap),
      'ST=' + (typeof ScrollTrigger),
      'Lenis=' + (typeof Lenis),
      'preDisplay=' + getComputedStyle(pre).display,
      'preInline=' + pre.getAttribute('style'),
      'subOpacity=' + getComputedStyle(sub).opacity,
      'subInline=' + sub.getAttribute('style'),
      'subTop=' + Math.round(sub.getBoundingClientRect().top),
      'subH=' + Math.round(sub.getBoundingClientRect().height),
      'heroH=' + Math.round(hero.getBoundingClientRect().height),
      'gridH=' + Math.round(grid.getBoundingClientRect().height),
      'preCount=' + q('#preCount').textContent,
      'rvIn=' + document.querySelectorAll('.rv.in').length + '/' + document.querySelectorAll('.rv').length,
      'errs=' + (window.__log.join(' ~ ') || 'none')
    ].join(' | ');
    document.body.appendChild(d);
  } catch (e) {
    var x = document.createElement('div');
    x.id = '__diag';
    x.textContent = 'DIAGFAIL:' + e.message;
    document.body.appendChild(x);
  }
}, 6000);
<\/script>
`;

h = h.replace('<body>', '<body>' + dbg);
fs.writeFileSync('dist/debug.html', h);
console.log('debug built');

/* Build a deterministic preview: reduced-motion + isolate one section at a time. */
const fs = require('fs');
let h = fs.readFileSync('dist/aurora.html', 'utf8');

const inject = `
<style>#pre{display:none !important;}</style>
<script>
(function () {
  var _mm = window.matchMedia.bind(window);
  window.matchMedia = function (q) {
    if (/prefers-reduced-motion/.test(q)) {
      return { matches: true, media: q, onchange: null,
        addEventListener: function () {}, removeEventListener: function () {},
        addListener: function () {}, removeListener: function () {} };
    }
    return _mm(q);
  };
  var p = new URLSearchParams(location.search);
  if (p.get('theme')) document.documentElement.setAttribute('data-theme', p.get('theme'));

  var only = p.get('only');
  function isolate() {
    if (!only) return;
    var keep = document.querySelector(only);
    Array.prototype.forEach.call(document.querySelectorAll('main > *'), function (el) {
      if (el !== keep) el.style.display = 'none';
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', isolate);
  else isolate();

  window.addEventListener('load', function () {
    isolate();
    window.scrollTo(0, 0);
    var d = document.createElement('div');
    d.id = '__meta';
    d.style.cssText = 'position:fixed;left:0;bottom:0;z-index:99999;font:11px monospace;background:#000;color:#0f0;padding:3px 8px';
    var probe = ['.hcard', '.sec-title', '.sec-idx', '.h-head', '.mw', '.bcard', '.vcard', '.fstep', '.cta h2', '.foot-word', '.device-msg', '.hero-title em', '.eyebrow'];
    d.textContent = 'only=' + (only || 'ALL') + ' theme=' + document.documentElement.getAttribute('data-theme') + ' || ' +
      probe.map(function (s) {
        var el = document.querySelector(s);
        if (!el) return s + '=MISSING';
        var cs = getComputedStyle(el), r = el.getBoundingClientRect();
        return s + '[op=' + cs.opacity + ',top=' + Math.round(r.top) + ',h=' + Math.round(r.height) + ',w=' + Math.round(r.width) + ']';
      }).join(' ');
    document.body.appendChild(d);
  });
})();
<\/script>
`;

h = h.replace('<body>', '<body>' + inject);
fs.writeFileSync('dist/preview.html', h);
console.log('preview built');

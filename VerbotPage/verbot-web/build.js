/* Build: inline css + js + vendor libs into single self-contained HTML files. */
const fs = require('fs');
const path = require('path');

const root = __dirname;
const srcDir = path.join(root, 'src');
const outDir = path.join(root, 'dist');

/* pages to build -> [source, output] */
const pages = [
  ['index.html', 'verbot.html'],
  ['login.html', 'verbot-login.html']
];

const read = (p) => fs.readFileSync(p, 'utf8');
const esc = (s) => s.replace(/<\/script>/gi, '<\\/script>');

function build(srcName, outName) {
  let html = read(path.join(srcDir, srcName));

  /* 1 · inline stylesheet */
  html = html.replace(
    /<link rel="stylesheet" href="([^"]+)"\s*\/?>/g,
    (m, href) => {
      const file = path.join(srcDir, href);
      if (!fs.existsSync(file)) return m;
      return '<style>\n' + read(file) + '\n</style>';
    }
  );

  /* 2 · inline scripts (vendor + hero3d + splash + app/login)
     esc() 防 </script> 提前闭合；three.min.js 是 esbuild 产物，体积大但本地打开零请求 */
  html = html.replace(
    /<script src="([^"]+)"><\/script>/g,
    (m, src) => {
      const file = path.resolve(srcDir, src);
      if (!fs.existsSync(file)) { console.warn('  ! missing', src); return m; }
      const code = read(file);
      return '<script data-src="' + path.basename(src) + '">\n' + esc(code) + '\n</script>';
    }
  );

  /* 3 · make cross-page links self-consistent in the dist build */
  if (outName === 'verbot.html')       html = html.split('login.html').join('verbot-login.html');
  if (outName === 'verbot-login.html') html = html.split('index.html').join('verbot.html');

  fs.mkdirSync(outDir, { recursive: true });
  const out = path.join(outDir, outName);
  fs.writeFileSync(out, html, 'utf8');

  const kb = (fs.statSync(out).size / 1024).toFixed(0);
  const leftovers = (html.match(/(src|href)="(?!https?:|data:|#)[^"]+"/g) || []);
  console.log('built ->', out);
  console.log('  size ->', kb + ' KB');
  console.log('  local refs left:', leftovers.length ? leftovers : 'none');
}

pages.forEach(([s, o]) => build(s, o));

/* 介绍页由 Vite 宿主从 frontend/public 直出：构建完顺手同步一份过去，
   并把「同目录的登录页」链接改写成宿主的路由，本地打开才不会出现 404 */
const SERVE_TARGET = path.resolve(root, '../../frontend/public/verbot.html');
if (process.argv.indexOf('--no-sync') < 0 && fs.existsSync(path.dirname(SERVE_TARGET))) {
  const built = read(path.join(outDir, 'verbot.html'));
  const served = built
    .split('href="verbot-login.html?mode=register"').join('href="/login?mode=register"')
    .split('href="verbot-login.html"').join('href="/login"');
  fs.writeFileSync(SERVE_TARGET, served, 'utf8');
  console.log('synced ->', SERVE_TARGET);
}

console.log('done.');

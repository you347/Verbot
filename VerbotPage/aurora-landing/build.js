/* Build: inline css + js + vendor libs into a single self-contained HTML. */
const fs = require('fs');
const path = require('path');

const root = __dirname;
const srcDir = path.join(root, 'src');
const outDir = path.join(root, 'dist');

let html = fs.readFileSync(path.join(srcDir, 'index.html'), 'utf8');

const read = (p) => fs.readFileSync(p, 'utf8');
const esc = (s) => s.replace(/<\/script>/gi, '<\\/script>');

/* 1 · inline stylesheet */
html = html.replace(
  /<link rel="stylesheet" href="([^"]+)"\s*\/?>/g,
  (m, href) => {
    const file = path.join(srcDir, href);
    if (!fs.existsSync(file)) return m;
    return '<style>\n' + read(file) + '\n</style>';
  }
);

/* 2 · inline scripts (vendor + app) */
html = html.replace(
  /<script src="([^"]+)"><\/script>/g,
  (m, src) => {
    const file = path.resolve(srcDir, src);
    if (!fs.existsSync(file)) { console.warn('  ! missing', src); return m; }
    const code = read(file);
    return '<script data-src="' + path.basename(src) + '">\n' + esc(code) + '\n</script>';
  }
);

fs.mkdirSync(outDir, { recursive: true });
const out = path.join(outDir, 'aurora.html');
fs.writeFileSync(out, html, 'utf8');

const kb = (fs.statSync(out).size / 1024).toFixed(0);
const leftovers = (html.match(/(src|href)="(?!https?:|data:|#)[^"]+"/g) || []);
console.log('built ->', out);
console.log('size  ->', kb + ' KB');
console.log('local refs left:', leftovers.length ? leftovers : 'none');

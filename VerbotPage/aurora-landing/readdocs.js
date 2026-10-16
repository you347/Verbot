const { execSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const SDK = 'E:/WorkBuddyGobal/WorkBuddyAI/resources/app.asar.unpacked/resources/plugins/workbuddy-builtin/skills/tencent-local-office-edit';
const PY = 'C:/Users/Lenovo/.workbuddy-ai/binaries/python/versions/3.13.12/python.exe';
const OUT = path.join(__dirname, 'docs');

const DOCS = [
  'agent配置数据模型.docx',
  'API接口文档.docx',
  '技术选型表.docx',
  '通信协议设计.docx',
  '系统架构设计.docx',
  '需求文档.docx',
  '项目先导文档.docx'
];
const BASE = 'C:/Users/Lenovo/Desktop/Verbot/doc/电子规划/p0/';
const P0 = 'C:/Users/Lenovo/Desktop/Verbot/doc/';

fs.mkdirSync(OUT, { recursive: true });

function run(args, input) {
  try {
    return execSync(`"${PY}" "${path.join(SDK, 'edsdk.py')}" call ${args}`, {
      input, encoding: 'utf8', maxBuffer: 1024 * 1024 * 64, cwd: SDK
    });
  } catch (e) { return 'ERROR: ' + (e.message || '') + '\n' + (e.stdout || ''); }
}

const report = [];
for (const name of DOCS) {
  const p = (name === '项目先导文档.docx') ? P0 + name : BASE + name;
  process.stderr.write('reading ' + name + '\n');
  run('open_file', JSON.stringify({ file_path: p, wait: true }));
  const raw = run('doc_resolve_document_structure', JSON.stringify({
    file_path: p, mode: 'full', text_preview_length: 400, limit: 0
  }));
  fs.writeFileSync(path.join(OUT, name + '.json'), raw, 'utf8');
  let n = 0, c = 0;
  try {
    const d = JSON.parse(raw);
    const nodes = d.nodes || d.items || [];
    n = nodes.length;
    c = nodes.reduce((s, x) => s + ((x.text_preview || x.preview || '').length), 0);
  } catch (e) {}
  report.push(`${name}: nodes=${n} chars=${c}`);
}
fs.writeFileSync(path.join(OUT, '_report.txt'), report.join('\n'));
console.log(report.join('\n'));

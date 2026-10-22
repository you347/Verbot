/**
 * 找出「用微号/纳米字号，但模板里写死了中文」的类 —— 违反「中文 ≥ 12px，微号只给记号」。
 * 动态文案（插值、绑定）这里看不见，要靠浏览器实测补。
 * 用法：node scripts/audit-micro.mjs
 */
import { readFileSync } from 'node:fs'
import { execSync } from 'node:child_process'

const HAN = /[一-鿿]/
let total = 0

for (const file of execSync('find src -name "*.vue"')
  .toString()
  .trim()
  .split('\n')) {
  const src = readFileSync(file, 'utf8')
  const tplEnd = src.lastIndexOf('</template>')
  if (tplEnd < 0) continue
  const tpl = src.slice(0, tplEnd)

  const classes = new Set()
  for (const m of src.slice(tplEnd).matchAll(/([^{}\n]+)\{[^}]*font-size: var\(--fs-(?:micro|nano)\)[^}]*\}/g)) {
    const last = m[1].trim().split(/\s+/).pop() || ''
    const cls = /\.([A-Za-z0-9_-]+)/.exec(last)
    if (cls) classes.add(cls[1])
  }

  for (const c of classes) {
    let at = -1
    while ((at = tpl.indexOf(c, at + 1)) !== -1) {
      const open = tpl.lastIndexOf('<', at)
      if (open < 0) continue
      const close = tpl.indexOf('>', at)
      if (close < 0) continue
      const inner = tpl.slice(close + 1, close + 61).replace(/\s+/g, ' ')
      if (HAN.test(inner)) {
        console.log(`${file}  .${c}  → ${inner}`)
        total++
        break
      }
    }
  }
}
console.log(`--- 中文字面量落在装饰字号上：${total}`)

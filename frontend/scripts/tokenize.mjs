/**
 * 用途：把散落的裸 px 间距 / 字号收进设计令牌（4px 网格 + --fs-* 阶梯）。
 * 规则：
 *   - padding / margin / gap 的每个数值：>=2px 的吸附到 4 的倍数并换成 --sp-* 令牌；0 和 1px（发丝/光学微调）保留。
 *   - font-size：9~10.5px 视为纯装饰 → --fs-nano / --fs-micro；
 *                11~12.5px 是「死区」→ --fs-xs；13~13.5px → --fs-sm；14~15 → base/md；16~17 → lg。
 *   - 只动单行声明，不跨行；不碰自定义属性（--xxx:），正因为它不在属性名白名单里。
 *   - 平局向下取整（6→4、10→8、14→12）：宁可紧一点，也不要撑破布局。
 *     需要反向吸附的地方（如 .btn 的 7px 14px）手动改，改完脚本不会再动它。
 * 用法：node scripts/tokenize.mjs <file...>        # 预览
 *       node scripts/tokenize.mjs --apply <file...> # 写盘
 */
import { readFileSync, writeFileSync } from 'node:fs'

const SP = [
  [4, '--sp-1'],
  [8, '--sp-2'],
  [12, '--sp-3'],
  [16, '--sp-4'],
  [20, '--sp-5'],
  [24, '--sp-6'],
  [32, '--sp-8'],
  [40, '--sp-10'],
  [48, '--sp-12'],
  [64, '--sp-16']
]

const FS = new Map([
  ['9px', 'var(--fs-nano)'],
  ['9.5px', 'var(--fs-nano)'],
  ['10px', 'var(--fs-micro)'],
  ['10.5px', 'var(--fs-micro)'],
  ['11px', 'var(--fs-xs)'],
  ['11.5px', 'var(--fs-xs)'],
  ['12px', 'var(--fs-xs)'],
  ['12.5px', 'var(--fs-sm)'],
  ['13px', 'var(--fs-sm)'],
  ['13.5px', 'var(--fs-base)'],
  ['14px', 'var(--fs-base)'],
  ['15px', 'var(--fs-md)'],
  ['16px', 'var(--fs-lg)'],
  ['17px', 'var(--fs-lg)']
])

function spToken(px) {
  let best = SP[0]
  for (const [v, t] of SP) if (Math.abs(v - px) < Math.abs(best[0] - px)) best = [v, t]
  return `var(${best[1]})`
}

/** 收一条 padding/margin 值：逐段吸附，0 / 1px / calc() / auto / var() 原样保留 */
function snapBox(value) {
  return value
    .split(/\s+/)
    .map((seg) => {
      const m = /^(-?)(\d+(?:\.\d+)?)px$/.exec(seg)
      if (!m) return seg
      const px = parseFloat(m[2])
      if (px <= 2) return seg
      const token = spToken(px)
      return m[1] ? `calc(${token} * -1)` : token
    })
    .join(' ')
}

const SIDES = '(?:-(?:top|right|bottom|left|inline-start|inline-end|inline|block-start|block-end|block))?'
const DECL = new RegExp(
  `^(?<indent>\\s*)(?<prop>(?:padding|margin|row-gap|column-gap|gap)${SIDES}|font-size)(?<colon>:)(?<value>[^;]+);(?<rest>\\s*)$`
)
const APPLY = process.argv[2] === '--apply'
const files = APPLY ? process.argv.slice(3) : process.argv.slice(2)

for (const file of files) {
  const lines = readFileSync(file, 'utf8').split('\n')
  const changes = []
  const out = lines.map((line, i) => {
    const m = DECL.exec(line)
    if (!m) return line
    const { indent, prop, colon, value, rest } = m.groups
    let next
    if (prop === 'font-size') {
      const key = value.trim()
      next = FS.get(key)
      if (!next) return line
    } else {
      const snapped = snapBox(value.trim())
      if (snapped === value.trim()) return line
      next = snapped
    }
    changes.push(`${i + 1}: ${prop}: ${value.trim()} -> ${next}`)
    return `${indent}${prop}${colon} ${next};${rest}`
  })
  if (changes.length) {
    console.log(`\n### ${file} (${changes.length})`)
    console.log(changes.join('\n'))
    if (APPLY) writeFileSync(file, out.join('\n'))
  }
}

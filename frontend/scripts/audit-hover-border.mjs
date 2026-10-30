#!/usr/bin/env node
/**
 * 本文件用途：零布局抖动边框审计（高定规范铁律：hover 不许靠"加边框"做提示）。
 * 两档判据：
 *   硬违规：:hover / :active / :focus 里出现 `border:` 简写或 `border-width` —— 必然改变盒子尺寸；
 *   待确认：状态里只改 `border-color`，但在我们的样式里找不到同族常驻边框声明
 *           （可能由 Element Plus 自带边框提供，故只列候选不判死）。
 * 合规做法：平时 `border: 1px solid var(--border)`（或 transparent 占位），状态只换色；
 *           或用 `box-shadow: inset 0 0 0 1px …` 描边。
 * 用法：node scripts/audit-hover-border.mjs
 */
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const SRC = file_url_to_path(new URL('../src', import.meta.url))
const STATE_RE = /:(hover|active|focus|focus-visible|focus-within)\b/
/** 伪类（含带参数的）整体摘掉，得到"基础选择器族" */
const PSEUDO_RE = /::?[\w-]+(?:\([^()]*\))?/g

function file_url_to_path(url) {
  // Windows 下 url.pathname 会给出 /C:/... 这种前导斜杠
  return decodeURIComponent(url.pathname).replace(/^\/([A-Za-z]:)/, '$1')
}

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (/\.(vue|css)$/.test(name)) out.push(p)
  }
  return out
}

/** 粗暴但够用：按 { 切块，块头是选择器，块体是声明 */
function parse_rules(css) {
  const out = []
  const re = /([^{}]+)\{([^{}]*)\}/g
  let m
  while ((m = re.exec(css))) {
    const header = m[1].replace(/\/\*[\s\S]*?\*\//g, '').trim()
    if (!header || header.startsWith('@')) continue
    // 声明体里的注释会让"(^|;) border:"这类锚点失效，必须先摘掉
    const body = m[2].replace(/\/\*[\s\S]*?\*\//g, '')
    for (const selector of header.split(',')) {
      const one = selector.trim()
      if (one) out.push({ selector: one, body })
    }
  }
  return out
}

/** 取最后一个 compound 并去掉伪类：.a .b:hover → .b */
function subject(selector) {
  const parts = selector.replace(PSEUDO_RE, '').trim().split(/\s+/)
  return parts[parts.length - 1] || ''
}

/**
 * 归一化主语：把修饰类折回基类。
 * `.pbtn--primary` → `.pbtn`，`.mcard__act.is-danger` → `.mcard__act`
 * —— 常驻边框通常写在基类上，变体只换颜色。
 */
function normalize(sel) {
  return sel
    .split('.')
    .filter((c) => c && !/^(is|has)-/.test(c))
    .map((c) => c.replace(/--[\w-]+$/, ''))
    .map((c) => `.${c}`)
    .join('')
}

const BORDER_DECL_RE = /(^|;)\s*(border|border-width|border-top|border-right|border-bottom|border-left)\s*:/
const BORDER_COLOR_RE = /(^|;)\s*border(?:-\w+)?-color\s*:/

const files = walk(SRC)
const parsed = []
/** 常驻边框的主语（跨文件收集：theme.css 的 .callout 要能被 interactions.css 的 hover 认出来） */
const bordered = new Set()
let scanned = 0

for (const file of files) {
  const text = readFileSync(file, 'utf8')
  const blocks = file.endsWith('.css') ? [text] : [...text.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1])
  if (!blocks.length) continue
  const css = blocks.join('\n')
  scanned += css.length
  const rules = parse_rules(css)
  parsed.push({ file, rules })
  for (const r of rules) {
    if (BORDER_DECL_RE.test(r.body)) bordered.add(normalize(subject(r.selector)))
  }
}

const hard = []
const advisory = []

for (const { file, rules } of parsed) {
  const rel = relative(SRC, file)
  for (const r of rules) {
    if (!STATE_RE.test(r.selector)) continue
    if (BORDER_DECL_RE.test(r.body)) {
      hard.push(`${rel}  ${r.selector}  → 状态里改 border/border-width，尺寸必然抖动`)
    } else if (BORDER_COLOR_RE.test(r.body) && !bordered.has(normalize(subject(r.selector)))) {
      advisory.push(`${rel}  ${r.selector}  → 状态只换 border-color，未找到常驻边框（若由 Element Plus 自带边框提供则合规）`)
    }
  }
}

for (const f of hard) console.log(`硬违规 ${f}`)
for (const f of advisory) console.log(`待确认 ${f}`)
console.log(`--- 零抖动边框：硬违规 ${hard.length} / 待确认 ${advisory.length}（扫描 ${Math.round(scanned / 1024)} KB 样式）`)


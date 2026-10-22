/**
 * 行级文本对比（LCS）。
 *
 * <p>为什么自己写：产出版本对比只需要"逐行增删"，引入 diff 库（jsdiff 等）会多一份
 * 运行时代码与一套自己的行切分规则。这里的实现只有几十行，行为可读可控。</p>
 *
 * <p>性能：先裁掉公共前后缀，再对中段做 LCS。典型场景（改了几行）中段很短，
 * 矩阵很小；极端场景（全文重写）由 {@code maxLines} 截断并如实标记，
 * 不假装对比了整份文件。</p>
 */

export type DiffKind = 'same' | 'add' | 'del'

export interface DiffRow {
  kind: DiffKind
  /** 旧文件行号（1 起；新增行为 null） */
  left_no: number | null
  /** 新文件行号（1 起；删除行为 null） */
  right_no: number | null
  text: string
}

export interface DiffResult {
  rows: DiffRow[]
  /** 新增行数 */
  added: number
  /** 删除行数 */
  removed: number
  /** 是否因超出行数上限被截断 */
  truncated: boolean
}

/** 单侧最多参与对比的行数（超过则截断，避免 O(n·m) 爆内存） */
const DEFAULT_MAX_LINES = 3000

function split_lines(text: string): string[] {
  // 统一换行，末尾换行不产生一个空行（否则每次都会多出一行"删除空行"）
  const normalized = text.replace(/\r\n?/g, '\n')
  if (normalized === '') return []
  const lines = normalized.split('\n')
  if (lines.length && lines[lines.length - 1] === '') lines.pop()
  return lines
}

/**
 * 行数统计（与 diff_lines 的切分规则一致：末尾换行不额外算一行）。
 * 界面上的「共 N 行」必须和实际参与对比的行数一致，否则 1 行的文件会显示成 2 行。
 */
export function count_lines(text: string): number {
  return split_lines(text).length
}

/**
 * 计算两份文本的行级差异。
 *
 * @param left  旧文本
 * @param right 新文本
 */
export function diff_lines(left: string, right: string, max_lines = DEFAULT_MAX_LINES): DiffResult {
  let a = split_lines(left)
  let b = split_lines(right)
  let truncated = false

  if (a.length > max_lines || b.length > max_lines) {
    a = a.slice(0, max_lines)
    b = b.slice(0, max_lines)
    truncated = true
  }

  // ---- 1. 裁公共前缀 ----
  let start = 0
  while (start < a.length && start < b.length && a[start] === b[start]) start += 1

  // ---- 2. 裁公共后缀 ----
  let end_a = a.length
  let end_b = b.length
  while (end_a > start && end_b > start && a[end_a - 1] === b[end_b - 1]) {
    end_a -= 1
    end_b -= 1
  }

  const mid_a = a.slice(start, end_a)
  const mid_b = b.slice(start, end_b)

  const rows: DiffRow[] = []
  let added = 0
  let removed = 0

  // 前缀：两侧行号同步前进
  for (let i = 0; i < start; i += 1) {
    rows.push({ kind: 'same', left_no: i + 1, right_no: i + 1, text: a[i] })
  }

  // ---- 3. 中段 LCS ----
  const n = mid_a.length
  const m = mid_b.length
  if (n === 0 && m === 0) {
    // 全同
  } else if (n === 0) {
    for (let j = 0; j < m; j += 1) {
      rows.push({ kind: 'add', left_no: null, right_no: start + j + 1, text: mid_b[j] })
      added += 1
    }
  } else if (m === 0) {
    for (let i = 0; i < n; i += 1) {
      rows.push({ kind: 'del', left_no: start + i + 1, right_no: null, text: mid_a[i] })
      removed += 1
    }
  } else {
    // dp[i][j] = mid_a[i..] 与 mid_b[j..] 的 LCS 长度
    const width = m + 1
    const dp = new Uint16Array((n + 1) * width)
    for (let i = n - 1; i >= 0; i -= 1) {
      for (let j = m - 1; j >= 0; j -= 1) {
        dp[i * width + j] =
          mid_a[i] === mid_b[j]
            ? dp[(i + 1) * width + (j + 1)] + 1
            : Math.max(dp[(i + 1) * width + j], dp[i * width + (j + 1)])
      }
    }

    let i = 0
    let j = 0
    while (i < n && j < m) {
      if (mid_a[i] === mid_b[j]) {
        rows.push({ kind: 'same', left_no: start + i + 1, right_no: start + j + 1, text: mid_a[i] })
        i += 1
        j += 1
      } else if (dp[(i + 1) * width + j] >= dp[i * width + (j + 1)]) {
        rows.push({ kind: 'del', left_no: start + i + 1, right_no: null, text: mid_a[i] })
        removed += 1
        i += 1
      } else {
        rows.push({ kind: 'add', left_no: null, right_no: start + j + 1, text: mid_b[j] })
        added += 1
        j += 1
      }
    }
    while (i < n) {
      rows.push({ kind: 'del', left_no: start + i + 1, right_no: null, text: mid_a[i] })
      removed += 1
      i += 1
    }
    while (j < m) {
      rows.push({ kind: 'add', left_no: null, right_no: start + j + 1, text: mid_b[j] })
      added += 1
      j += 1
    }
  }

  // 后缀：两侧行号继续同步
  for (let k = 0; k < a.length - end_a; k += 1) {
    rows.push({
      kind: 'same',
      left_no: end_a + k + 1,
      right_no: end_b + k + 1,
      text: a[end_a + k]
    })
  }

  return { rows, added, removed, truncated }
}

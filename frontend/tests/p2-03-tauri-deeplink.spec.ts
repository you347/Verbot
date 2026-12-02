/**
 * 本文件用途：P2-03「Tauri task_id 深链」前端门禁 —— 深链解析与点击激活归一。
 * 覆盖：
 *   1. `parse_task_deep_link`：站内路径 / `?task=` / `?task_id=` / `verbot://` / `desktop://` /
 *      裸 ID / 非法 / 空 / 超大 ID 边界；
 *   2. `normalize_desktop_activation`（通知点击 payload 归一）：task_id 优先、deep_link 兜底、
 *      无 id 时两者皆 null；
 *   3. `desktop_activation_target` / `task_deep_link`：合法 id → `/tasks/:id`，非法 → 不深链。
 * 边界：这是纯函数门禁，不启动 Tauri 壳；真实系统通知的弹出/点击见
 *   doc/wavec/P2-03-报告.md 的「真机证据范围」。
 */
import { describe, expect, it } from 'vitest'
import {
  desktop_activation_target,
  normalize_desktop_activation,
  normalize_task_id,
  parse_task_deep_link,
  task_deep_link
} from '@/api/desktop'

/** 19 位是 Rust / 前端共同的上限（TASK_ID_RE 最多 19 位，Rust `len() > 19` 拒绝） */
const ID_19 = '9999999999999999999'
/** 20 位：两边都必须拒绝 */
const ID_20 = '10000000000000000000'

/* -------------------------------------------------------------------------- */
/* 1. 深链解析                                                                */
/* -------------------------------------------------------------------------- */

describe('P2-03 · parse_task_deep_link 接受的任务深链', () => {
  it.each([
    ['task_id 裸值', '12', '12'],
    ['站内路径', '/tasks/12', '12'],
    ['单数路径 + 尾斜杠', '/task/12/', '12'],
    ['带 query 的站内路径', '/tasks/12?tab=steps', '12'],
    ['?task=', '?task=12', '12'],
    ['?task_id=', '?task_id=12', '12'],
    ['裸 query', 'task=12', '12'],
    ['裸 query（task_id）', 'task_id=12', '12'],
    ['hash 路由', '#/tasks/12', '12'],
    ['完整 URL', 'http://localhost:5175/tasks/12', '12'],
    ['完整 URL + hash 路由', 'http://localhost:5175/#/tasks/12', '12'],
    ['verbot:// 协议', 'verbot://tasks/12', '12'],
    ['verbot:// 单数', 'verbot://task/12', '12'],
    ['desktop:// 协议', 'desktop://tasks/12', '12'],
    ['desktop:// 单数 + 尾斜杠', 'desktop://task/12/', '12'],
    ['19 位边界 ID', `/tasks/${ID_19}`, ID_19]
  ])('%s → task_id=%s 且 path=/tasks/{id}', (_label, raw, expected) => {
    expect(parse_task_deep_link(raw)).toEqual({
      task_id: expected,
      path: `/tasks/${expected}`
    })
  })

  it('数值形态的 ID 走 normalize_task_id 的同一口径（正整数、无前导零）', () => {
    expect(normalize_task_id(12)).toBe('12')
    expect(normalize_task_id(' 12 ')).toBe('12')
    expect(normalize_task_id(0)).toBeNull()
    expect(normalize_task_id(-1)).toBeNull()
    expect(normalize_task_id(1.5)).toBeNull()
    expect(normalize_task_id('0012')).toBeNull()
    expect(normalize_task_id('new')).toBeNull()
  })
})

describe('P2-03 · parse_task_deep_link 拒绝的输入（一律不深链）', () => {
  it.each([
    ['空串', ''],
    ['纯空白', '   '],
    ['任务新建别名', '/tasks/new'],
    ['零 ID', '/tasks/0'],
    ['前导零', '/tasks/0012'],
    ['负 ID', '/tasks/-1'],
    ['非数字 ID', '/tasks/abc'],
    ['空 ID 段', '/tasks//12'],
    ['裸零', '0'],
    ['裸负数', '-1'],
    ['脚本注入', 'javascript:alert(1)'],
    ['query 里的 new', '?task=new'],
    ['空 query 值', '?task='],
    ['verbot:// 非法 ID', 'verbot://tasks/new'],
    ['desktop:// 事件名（不是任务链接）', 'desktop://notify-activated'],
    ['超长 20 位 ID', `/tasks/${ID_20}`],
    ['超过 2048 字符', `x${'x'.repeat(2048)}`]
  ])('%s', (_label, raw) => {
    expect(parse_task_deep_link(raw), raw).toBeNull()
  })

  it('非字符串输入不抛错，返回 null', () => {
    for (const raw of [null, undefined, 12, {}, [], true]) {
      expect(parse_task_deep_link(raw)).toBeNull()
    }
  })
})

/* -------------------------------------------------------------------------- */
/* 2. 通知点击 payload 归一                                                    */
/* -------------------------------------------------------------------------- */

describe('P2-03 · normalize_desktop_activation（Rust 事件 payload）', () => {
  it('task_id 优先，deep_link 兜底，最终统一成 /tasks/{id}', () => {
    expect(normalize_desktop_activation({ task_id: 12 })).toEqual({
      task_id: '12',
      deep_link: '/tasks/12'
    })
    expect(normalize_desktop_activation({ task_id: ' 7 ' })).toEqual({
      task_id: '7',
      deep_link: '/tasks/7'
    })
    expect(normalize_desktop_activation({ task_id: null, deep_link: '/tasks/7' })).toEqual({
      task_id: '7',
      deep_link: '/tasks/7'
    })
    expect(normalize_desktop_activation({ deep_link: '?task_id=9' })).toEqual({
      task_id: '9',
      deep_link: '/tasks/9'
    })
    expect(normalize_desktop_activation({ deep_link: 'desktop://tasks/9' })).toEqual({
      task_id: '9',
      deep_link: '/tasks/9'
    })
  })

  it('task_id 非法时退回 deep_link；两者都非法则 task_id/deep_link 均为 null', () => {
    expect(normalize_desktop_activation({ task_id: 'new', deep_link: '/tasks/9' })).toEqual({
      task_id: '9',
      deep_link: '/tasks/9'
    })
    for (const payload of [
      {},
      { task_id: null, deep_link: null },
      { task_id: 0 },
      { task_id: 'abc', deep_link: '/tasks/new' },
      { deep_link: 'javascript:alert(1)' },
      null,
      undefined,
      'task_id=12',
      42
    ]) {
      expect(normalize_desktop_activation(payload), JSON.stringify(payload)).toEqual({
        task_id: null,
        deep_link: null
      })
    }
  })
})

/* -------------------------------------------------------------------------- */
/* 3. 路由目标映射                                                             */
/* -------------------------------------------------------------------------- */

describe('P2-03 · 激活 payload → 路由目标', () => {
  it('合法 task_id → task_detail（最终由 router 归一为 /tasks/{id}）', () => {
    expect(desktop_activation_target({ task_id: 12 })).toEqual({
      name: 'task_detail',
      params: { task_id: '12' }
    })
    expect(desktop_activation_target({ deep_link: '/tasks/7' })).toEqual({
      name: 'task_detail',
      params: { task_id: '7' }
    })
  })

  it('无 / 非法 task_id → 不深链（返回 null，主窗由 Rust 打开）', () => {
    for (const payload of [
      {},
      { task_id: null },
      { task_id: 0 },
      { task_id: 'new' },
      { deep_link: '/tasks/0' },
      { deep_link: '/tasks/new' },
      null,
      undefined
    ]) {
      expect(desktop_activation_target(payload), JSON.stringify(payload)).toBeNull()
    }
  })

  it('task_deep_link 只对合法 ID 产出规范路径', () => {
    expect(task_deep_link(12)).toBe('/tasks/12')
    expect(task_deep_link(' 34 ')).toBe('/tasks/34')
    for (const bad of ['abc', 'new', 0, -3, 1.5, null, undefined, {}, ID_20]) {
      expect(task_deep_link(bad), String(bad)).toBeNull()
    }
  })
})
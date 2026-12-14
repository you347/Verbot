/**
 * 本文件用途：注册生日选择器门禁。
 * 覆盖：8 岁边界、可选为空、注册请求接线、后端/契约字段存在。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { birthday_bounds } from '@/react/beui-host/adapters/BirthdayPicker'

const LOGIN = readFileSync(resolve(process.cwd(), 'src/views/Login.vue'), 'utf8')
const AUTH_API = readFileSync(resolve(process.cwd(), 'src/api/auth.ts'), 'utf8')
const REGISTER_REQUEST = readFileSync(
  resolve(
    process.cwd(),
    '../backend-java/src/main/java/com/verbot/auth/dto/request/RegisterRequest.java'
  ),
  'utf8'
)
const CONTRACT = readFileSync(resolve(process.cwd(), '../contracts/openapi/java-api.yaml'), 'utf8')

describe('生日边界', () => {
  it('最晚可选日期是 8 年前的昨天（严格大于 8 岁）', () => {
    const bounds = birthday_bounds(new Date(2026, 11, 13))
    expect(bounds.max).toBe('2018-12-12')
    expect(bounds.min).toBe('1906-12-13')
  })
})

describe('注册生日接线', () => {
  it('Login 表单可选、校验并随注册请求提交', () => {
    expect(LOGIN).toContain('BirthdayPickerHost')
    expect(LOGIN).toContain("birthday: register_form.birthday || undefined")
    expect(LOGIN).toContain('function birthday_valid(')
    expect(LOGIN).toContain("toast('生日需早于今天且年龄大于 8 岁', 'error')")
  })

  it('前端类型、Java DTO 与 OpenAPI 契约都有 birthday', () => {
    expect(AUTH_API).toContain('birthday?: string')
    expect(REGISTER_REQUEST).toContain('private LocalDate birthday;')
    expect(CONTRACT).toContain('birthday:')
  })
})

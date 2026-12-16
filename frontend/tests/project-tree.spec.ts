// @vitest-environment happy-dom
/**
 * 项目树「未归档」唯一性门禁：inbox 项目自身会话与 project_id=null 的历史会话
 * 必须合并到同一行，不能渲染两个「未归档」。
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useProjectStore } from '@/stores/project'
import { useSessionStore } from '@/stores/session'
import type { ProjectItem } from '@/api/projects'
import type { SessionListItem } from '@/api/session'

function project(partial: Partial<ProjectItem> & Pick<ProjectItem, 'id' | 'name'>): ProjectItem {
  return {
    workspace_path: '',
    pinned: false,
    archived: false,
    is_inbox: false,
    session_count: 0,
    last_message_at: null,
    created_at: '',
    updated_at: '',
    ...partial
  }
}

function session(
  session_id: string,
  project_id: number | null,
  last_message_at: string
): SessionListItem {
  return {
    session_id,
    title: session_id,
    project_id,
    pinned: false,
    last_message_at,
    task_count: 1,
    last_task_status: 'done'
  } as unknown as SessionListItem
}

beforeEach(() => {
  setActivePinia(createPinia())
})

describe('项目树 · 未归档唯一性', () => {
  it('inbox 自身会话与 project_id=null 历史会话合并为一行', () => {
    const project_store = useProjectStore()
    const session_store = useSessionStore()
    project_store.projects = [
      project({ id: 8, name: '未归档', is_inbox: true }),
      project({ id: 11, name: '冒烟项目' })
    ]
    session_store.sessions = [
      session('s1', null, '2026-12-16T10:00:00'),
      session('s2', null, '2026-12-16T11:00:00'),
      session('s3', 8, '2026-12-16T09:00:00')
    ]

    const inbox_groups = project_store.tree.filter((group) => group.project.is_inbox)

    expect(inbox_groups).toHaveLength(1)
    expect(inbox_groups[0].sessions.map((item) => item.session_id)).toEqual(['s2', 's1', 's3'])
  })

  it('没有 inbox 项目时用 -1 兜底，也只出现一行', () => {
    const project_store = useProjectStore()
    const session_store = useSessionStore()
    project_store.projects = [project({ id: 11, name: '冒烟项目' })]
    session_store.sessions = [
      session('s1', null, '2026-12-16T10:00:00'),
      session('s2', null, '2026-12-16T11:00:00')
    ]

    const inbox_groups = project_store.tree.filter((group) => group.project.is_inbox)

    expect(inbox_groups).toHaveLength(1)
    expect(inbox_groups[0].project.id).toBe(-1)
    expect(inbox_groups[0].sessions).toHaveLength(2)
  })
})

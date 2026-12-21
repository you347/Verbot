/**
 * 本文件用途：项目维度的全局状态 —— 左侧栏「项目 → 对话」树的数据源。
 * 依据契约：contracts/openapi/java-api.yaml（tag: project，2026-12-11）
 * 主要责任：
 *   1. 维护项目列表（GET /projects），创建/改名/置顶/归档/删除后的局部同步；
 *   2. 维护当前选中的项目（新建任务时使用）；
 *   3. 提供按项目分组的会话视图（会话仍由 session store 维护）。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import * as projectApi from '@/api/projects'
import type { ProjectCreateRequest, ProjectItem, ProjectUpdateRequest } from '@/api/projects'
import { useSessionStore } from '@/stores/session'
import type { SessionListItem } from '@/api/session'

/** 项目下的一条会话（保持 SessionListItem 原字段，便于直接复用侧栏渲染） */
export interface ProjectSessionGroup {
  project: ProjectItem
  sessions: SessionListItem[]
}

export const useProjectStore = defineStore('project', () => {
  const projects = ref<ProjectItem[]>([])
  const loading = ref(false)
  const loaded = ref(false)
  /** 新建任务选中的项目（未选择时为 null） */
  const selected_project_id = ref<number | null>(null)

  const selected_project = computed(
    () => projects.value.find((p) => p.id === selected_project_id.value) ?? null
  )

  /** 可新建任务的项目（排除未归档与归档项目） */
  const task_projects = computed(() =>
    projects.value.filter((p) => !p.is_inbox && !p.archived)
  )

  async function load(include_archived = false, force = false): Promise<void> {
    if (loading.value) return
    if (loaded.value && !force) return
    loading.value = true
    try {
      projects.value = await projectApi.listProjects(include_archived)
      loaded.value = true
      if (
        selected_project_id.value != null &&
        !projects.value.some((p) => p.id === selected_project_id.value)
      ) {
        selected_project_id.value = null
      }
    } finally {
      loading.value = false
    }
  }

  async function refresh(): Promise<void> {
    await load(true, true)
  }

  async function create(payload: ProjectCreateRequest): Promise<ProjectItem> {
    const project = await projectApi.createProject(payload)
    projects.value = [project, ...projects.value.filter((p) => p.id !== project.id)]
    selected_project_id.value = project.id
    return project
  }

  async function update(project_id: number, payload: ProjectUpdateRequest): Promise<ProjectItem> {
    const updated = await projectApi.updateProject(project_id, payload)
    projects.value = projects.value.map((p) => (p.id === updated.id ? updated : p))
    return updated
  }

  async function remove(project_id: number): Promise<void> {
    await projectApi.deleteProject(project_id)
    projects.value = projects.value.filter((p) => p.id !== project_id)
    if (selected_project_id.value === project_id) {
      selected_project_id.value = null
    }
  }

  function select(project_id: number | null): void {
    selected_project_id.value = project_id
  }

  /**
   * 项目树：项目按 pinned、sort_order、updated_at 排；会话按置顶、最近消息排。
   * 会话数据来自 session store；project_id 为空的历史会话归入同一条「未归档」。
   */
  const tree = computed<ProjectSessionGroup[]>(() => {
    const session_store = useSessionStore()
    const by_project = new Map<number | null, SessionListItem[]>()
    for (const session of session_store.sessions) {
      const key = session.project_id ?? null
      const list = by_project.get(key) ?? []
      list.push(session)
      by_project.set(key, list)
    }
    const sort_sessions = (list: SessionListItem[]): SessionListItem[] =>
      list.sort((a, b) => {
        if (a.pinned !== b.pinned) return a.pinned ? -1 : 1
        const at = a.last_message_at ?? ''
        const bt = b.last_message_at ?? ''
        if (at !== bt) return at < bt ? 1 : -1
        return a.session_id.localeCompare(b.session_id)
      })
    for (const list of by_project.values()) sort_sessions(list)

    const inbox = projects.value.find((p) => p.is_inbox)
    // 没有 project_id 的历史会话必须并入 inbox 同一行；此前 append 一份 inbox
    // 会造成两个「未归档」（一个有项目自身会话、一个装历史会话）。
    const orphan_sessions = by_project.get(null) ?? []
    const groups: ProjectSessionGroup[] = projects.value.map((project) => {
      const own = by_project.get(project.id) ?? []
      const sessions =
        project.is_inbox && orphan_sessions.length
          ? sort_sessions([...own, ...orphan_sessions])
          : own
      return { project, sessions }
    })
    if (!inbox && orphan_sessions.length) {
      groups.push({
        project: {
          id: -1,
          name: '未归档',
          workspace_path: '',
          folders: [],
          folders_version: 0,
          pinned: false,
          archived: false,
          is_inbox: true,
          session_count: 0,
          last_message_at: null,
          created_at: '',
          updated_at: ''
        } as ProjectItem,
        sessions: orphan_sessions
      })
    }
    return groups
  })

  return {
    projects,
    loading,
    loaded,
    selected_project_id,
    selected_project,
    task_projects,
    tree,
    load,
    refresh,
    create,
    update,
    remove,
    select
  }
})

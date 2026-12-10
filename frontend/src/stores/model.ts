/**
 * 本文件用途：多模型列表的全局状态（设置页 / Agent 表单 / 输入条共用）。
 * 数据源：GET /api/v1/models（真实接口，不造数）。
 * 口径：models 保存全量（含停用，供设置页）；active_models 只含启用项，
 *       供智能体选择与输入条切换（停用模型后端会拒绝派发）。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import * as modelApi from '@/api/models'
import type { ModelCreateRequest, ModelItem, ModelUpdateRequest } from '@/api/models'

export const useModelStore = defineStore('model', () => {
  /** 全量模型（含停用项） */
  const models = ref<ModelItem[]>([])
  /** 加载态 */
  const loading = ref(false)
  /** 是否已成功拉取过（供输入条/表单避免重复请求） */
  const loaded = ref(false)

  /** 只含启用项，按 sort_order 升序（后端已排序，这里保持顺序） */
  const active_models = computed(() => models.value.filter((m) => m.is_active))

  /** 全量刷新；include_inactive=false 时仅启用项（会覆盖本地缓存） */
  async function fetchModels(include_inactive = true): Promise<void> {
    loading.value = true
    try {
      models.value = await modelApi.listModels(include_inactive)
      loaded.value = true
    } finally {
      loading.value = false
    }
  }

  /** 懒加载：已加载过则跳过（输入条首次出现时调用） */
  async function ensureModels(): Promise<void> {
    if (loaded.value || loading.value) return
    await fetchModels(true)
  }

  /** 按 ID 查找（含停用项） */
  function byId(id: number | null | undefined): ModelItem | null {
    if (id == null) return null
    return models.value.find((m) => m.id === id) ?? null
  }

  async function createModel(payload: ModelCreateRequest): Promise<ModelItem> {
    const created = await modelApi.createModel(payload)
    await fetchModels(true)
    return created
  }

  async function updateModel(id: number, payload: ModelUpdateRequest): Promise<ModelItem> {
    const updated = await modelApi.updateModel(id, payload)
    await fetchModels(true)
    return updated
  }

  async function deleteModel(id: number): Promise<void> {
    await modelApi.deleteModel(id)
    await fetchModels(true)
  }

  return {
    models,
    active_models,
    loading,
    loaded,
    fetchModels,
    ensureModels,
    byId,
    createModel,
    updateModel,
    deleteModel
  }
})

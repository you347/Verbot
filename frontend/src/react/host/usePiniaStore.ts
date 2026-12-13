/**
 * 在 React 区域里消费现有 Pinia store（事件 Trace / 任务 / Job）。
 *
 * 背景：B 方案下任务追踪主体是 React，但事件 Trace 的游标、去重、降级状态
 * 已经收敛在 `stores/eventTrace.ts`，不能在 React 里再写一套取数逻辑。
 * 这里直接复用同一个 store 实例，并用 Vue 的 `watch` 把响应式变更转成一次重渲染。
 *
 * 边界：只读消费；写操作仍调用 store 自身的方法（load / refresh / load_more）。
 */
import { useEffect, useReducer } from "react";
import { watch } from "vue";
import type { Pinia } from "pinia";
import { pinia } from "@/stores/pinia";

export function use_pinia_store<T extends object>(use_store: (pinia: Pinia) => T): T {
  const store = use_store(pinia);
  const [, force] = useReducer((n: number) => n + 1, 0);

  useEffect(() => {
    // deep 覆盖 streams / events 这类嵌套引用；默认 flush 由 Vue 微任务合并多次写入
    const stop = watch(store, () => force(), { deep: true });
    return () => stop();
  }, [store]);

  return store;
}

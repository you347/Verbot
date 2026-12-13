/**
 * 执行计划适配器：beUI TodoList。
 *
 * 状态映射由 Vue 侧完成，这里只接收已经收敛好的四态：
 * pending / in-progress / completed / cancelled。
 */
import { TodoList, type TodoItem } from "@beui/components/agents/todo-list";
import BeUISurface from "../BeUISurface";

export interface StepTodoListProps {
  items: TodoItem[];
  title?: string;
  maxHeight?: number;
}

const LABELS = {
  title: "执行计划",
  label: "Agent 执行计划",
  progress: "已完成 {completed} / {total} 项",
  empty: "暂无步骤",
  pending: "待执行",
  inProgress: "执行中",
  completed: "已完成",
  cancelled: "未完成",
};

export default function StepTodoList({
  items,
  title = "执行计划",
  maxHeight = 260,
}: StepTodoListProps) {
  return (
    <BeUISurface className="h-auto w-full">
      <TodoList items={items} title={title} maxHeight={maxHeight} labels={LABELS} />
    </BeUISurface>
  );
}

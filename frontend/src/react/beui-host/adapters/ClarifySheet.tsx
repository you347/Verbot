/**
 * 提问板适配器：beUI BottomSheet。
 *
 * 提问从「输入框上方一直占位的面板」改为可拖拽的底部抽屉：
 * 打开时专注回答，向下拖或点遮罩即暂时收起；收起后聊天区照常操作。
 * 卡片本体仍是 Vue 的 ClarifyCard（复用其提交 / 跳过 / 状态逻辑），
 * 通过 VueIsland 嵌进 React 抽屉，共享同一个 pinia。
 */
import type { Component } from "vue";
import { BottomSheet } from "@beui/components/motion/bottom-sheet";
import VueIsland from "@/react/host/VueIsland";

/** 稳定 loader：避免 VueIsland 重复 import / 重建 app */
const load_clarify_card = () => import("@/components/workbench/ClarifyCard.vue");

export interface ClarifySheetProps {
  open: boolean;
  /** metadata.clarify（父级已归一化）；null 时抽屉内不渲染卡片。 */
  clarify: Record<string, unknown> | null;
  /** 当前任务命令模式（plan 时提问板展示「切回执行模式并继续」） */
  task_command_mode?: string | null;
  on_open_change: (open: boolean) => void;
}

export default function ClarifySheet({ open, clarify, task_command_mode, on_open_change }: ClarifySheetProps) {
  return (
    <BottomSheet
      open={open}
      onOpenChange={on_open_change}
      snapPoints={[0.68, 0.92]}
      title="Agent 需要你确认几个细节"
      description="回答后按你的选择继续；也可以先收起，稍后再答。"
    >
      {clarify ? (
        <VueIsland
          component={load_clarify_card as () => Promise<{ default: Component }>}
          props={{
            clarify,
            variant: "composer",
            task: task_command_mode ? { command_mode: task_command_mode } : null
          }}
        />
      ) : null}
    </BottomSheet>
  );
}

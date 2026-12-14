/**
 * 规格文档面板（右栏「规格文档」标签）。
 *
 * 对应 Kiro 风格的 Spec：把「需求 / 设计 / 任务」写成一份可复用的文档，
 * 再一键生成结构化提示词交给输入条创建任务。
 *
 * 数据真实性：列表/详情/保存/删除全部走 /api/v1/specs；失败原因原样展示，
 * 不在前端伪造文档、进度或成功状态。没有规格时显示空态。
 */
import { useEffect, useMemo, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { ElMessage } from "@/ui/message";
import { FilePlus2, Loader2, ScrollText, Trash2 } from "lucide-react";
import { cn } from "@beui/lib/utils";
import { format_datetime } from "@/utils/format";
import {
  createSpec,
  deleteSpec,
  listSpecs,
  updateSpec,
  type SpecDocument,
} from "@/api/spec";

export interface SpecZoneProps {
  /** 输入条带来的种子文本：新草稿直接放进「需求」 */
  seed?: string;
  onConsumeSeed?: () => void;
  /** 「用规格创建任务」：把结构化提示词交回父级填进输入条 */
  onUseSpec?: (text: string) => void;
}

interface EditorState {
  id: number | null;
  title: string;
  requirement: string;
  design: string;
  tasks: string;
}

const EMPTY_EDITOR: EditorState = {
  id: null,
  title: "",
  requirement: "",
  design: "",
  tasks: "",
};

function editor_from(spec: SpecDocument): EditorState {
  return {
    id: spec.id,
    title: spec.title,
    requirement: spec.requirement ?? "",
    design: spec.design ?? "",
    tasks: spec.tasks ?? "",
  };
}

function preview_text(spec: SpecDocument): string {
  const source = spec.requirement || spec.design || spec.tasks || "";
  const line = source.split("\n").map((part) => part.trim()).find(Boolean) ?? "";
  return line.slice(0, 72);
}

function build_prompt(editor: EditorState): string {
  const sections: string[] = [];
  if (editor.requirement.trim()) sections.push(`## 需求\n${editor.requirement.trim()}`);
  if (editor.design.trim()) sections.push(`## 设计\n${editor.design.trim()}`);
  if (editor.tasks.trim()) sections.push(`## 任务\n${editor.tasks.trim()}`);
  return `请按照以下规格执行任务。\n\n# 规格：${editor.title.trim()}\n\n${sections.join("\n\n")}`;
}

export default function SpecZone({ seed, onConsumeSeed, onUseSpec }: SpecZoneProps) {
  const [specs, set_specs] = useState<SpecDocument[]>([]);
  const [loading, set_loading] = useState(true);
  const [error, set_error] = useState("");
  const [editor, set_editor] = useState<EditorState | null>(null);
  const [saving, set_saving] = useState(false);
  const [save_error, set_save_error] = useState("");
  const [confirm_delete, set_confirm_delete] = useState(false);

  async function load(): Promise<void> {
    set_loading(true);
    set_error("");
    try {
      set_specs(await listSpecs());
    } catch (e) {
      set_error(e instanceof Error && e.message ? e.message : "规格文档读取失败");
    } finally {
      set_loading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  useEffect(() => {
    if (!seed || !seed.trim()) return;
    set_editor({
      ...EMPTY_EDITOR,
      requirement: seed.trim(),
    });
    set_save_error("");
    set_confirm_delete(false);
    onConsumeSeed?.();
    // seed 只消费一次；onConsumeSeed 由父级清空
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seed]);

  function start_new(): void {
    set_editor({ ...EMPTY_EDITOR });
    set_save_error("");
    set_confirm_delete(false);
  }

  function start_edit(spec: SpecDocument): void {
    set_editor(editor_from(spec));
    set_save_error("");
    set_confirm_delete(false);
  }

  function back_to_list(): void {
    set_editor(null);
    set_save_error("");
    set_confirm_delete(false);
  }

  async function save(): Promise<void> {
    if (!editor) return;
    const title = editor.title.trim();
    if (!title) {
      set_save_error("请先填写规格标题");
      return;
    }
    set_saving(true);
    set_save_error("");
    try {
      if (editor.id == null) {
        await createSpec({
          title,
          requirement: editor.requirement,
          design: editor.design,
          tasks: editor.tasks,
        });
      } else {
        await updateSpec(editor.id, {
          title,
          requirement: editor.requirement,
          design: editor.design,
          tasks: editor.tasks,
        });
      }
      await load();
      set_editor(null);
      ElMessage.success("规格已保存");
    } catch (e) {
      set_save_error(e instanceof Error && e.message ? e.message : "保存失败");
    } finally {
      set_saving(false);
    }
  }

  async function remove(): Promise<void> {
    if (!editor?.id) return;
    if (!confirm_delete) {
      set_confirm_delete(true);
      return;
    }
    set_saving(true);
    set_save_error("");
    try {
      await deleteSpec(editor.id);
      await load();
      set_editor(null);
      set_confirm_delete(false);
      ElMessage.success("规格已删除");
    } catch (e) {
      set_save_error(e instanceof Error && e.message ? e.message : "删除失败");
    } finally {
      set_saving(false);
    }
  }

  function use_for_task(): void {
    if (!editor) return;
    if (!editor.title.trim()) {
      set_save_error("请先填写规格标题");
      return;
    }
    const has_content =
      editor.requirement.trim() || editor.design.trim() || editor.tasks.trim();
    if (!has_content) {
      set_save_error("规格内容为空，至少填写需求、设计或任务中的一段");
      return;
    }
    onUseSpec?.(build_prompt(editor));
    ElMessage.success("规格已填入输入条");
  }

  /** 输入区内 Ctrl/⌘+S 保存（不劫持浏览器原生编辑快捷键） */
  function on_editor_keydown(event: ReactKeyboardEvent<HTMLDivElement>): void {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      void save();
    }
  }

  const count_label = useMemo(() => `${specs.length} 份`, [specs.length]);

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-vb-bg text-vb-text">
      <header className="flex shrink-0 items-center gap-2 border-b border-vb-border px-3 py-2">
        <ScrollText size={15} className="text-vb-text-2" />
        <span className="text-[13px] font-medium">规格文档</span>
        <span className="text-[11px] text-vb-text-3">{count_label}</span>
        <div className="ml-auto flex items-center gap-1.5">
          {editor ? (
            <button
              type="button"
              onClick={back_to_list}
              className="h-7 rounded-vb-sm border border-vb-border px-2.5 text-[12px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover hover:text-vb-text"
            >
              返回列表
            </button>
          ) : (
            <button
              type="button"
              onClick={start_new}
              className="inline-flex h-7 items-center gap-1 rounded-vb-sm bg-vb-accent px-2.5 text-[12px] font-medium text-[var(--accent-contrast,#0d0d0d)] transition-opacity hover:opacity-90"
            >
              <FilePlus2 size={13} />
              新建规格
            </button>
          )}
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {editor ? (
          <div className="flex flex-col gap-3 px-3 py-3" onKeyDown={on_editor_keydown}>
            <label className="flex flex-col gap-1">
              <span className="text-[11px] font-medium text-vb-text-3">标题</span>
              <input
                value={editor.title}
                onChange={(event) => set_editor({ ...editor, title: event.target.value })}
                placeholder="例如：用户登录重构"
                maxLength={200}
                className="h-8 rounded-vb-sm border border-vb-border bg-vb-surface px-2.5 text-[13px] text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-accent"
              />
            </label>

            <label className="flex flex-col gap-1">
              <span className="text-[11px] font-medium text-vb-text-3">需求</span>
              <textarea
                value={editor.requirement}
                onChange={(event) =>
                  set_editor({ ...editor, requirement: event.target.value })
                }
                rows={4}
                placeholder="这次要解决什么问题？约束与验收标准是什么？"
                className="min-h-[88px] resize-y rounded-vb-sm border border-vb-border bg-vb-surface px-2.5 py-2 text-[12.5px] leading-relaxed text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-accent"
              />
            </label>

            <label className="flex flex-col gap-1">
              <span className="text-[11px] font-medium text-vb-text-3">设计</span>
              <textarea
                value={editor.design}
                onChange={(event) => set_editor({ ...editor, design: event.target.value })}
                rows={4}
                placeholder="打算怎么实现？关键取舍、改动范围、风险点。"
                className="min-h-[88px] resize-y rounded-vb-sm border border-vb-border bg-vb-surface px-2.5 py-2 text-[12.5px] leading-relaxed text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-accent"
              />
            </label>

            <label className="flex flex-col gap-1">
              <span className="text-[11px] font-medium text-vb-text-3">任务</span>
              <textarea
                value={editor.tasks}
                onChange={(event) => set_editor({ ...editor, tasks: event.target.value })}
                rows={5}
                placeholder="按顺序列出可执行步骤，一条一行。"
                className="min-h-[104px] resize-y rounded-vb-sm border border-vb-border bg-vb-surface px-2.5 py-2 text-[12.5px] leading-relaxed text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-accent"
              />
            </label>

            {save_error ? (
              <p className="m-0 rounded-vb-sm bg-[var(--st-error-tint)] px-2.5 py-1.5 text-[11px] text-vb-error">
                {save_error}
              </p>
            ) : null}

            <div className="flex flex-wrap items-center gap-2 border-t border-vb-border pt-2.5">
              <button
                type="button"
                disabled={saving}
                onClick={() => void save()}
                className="inline-flex h-7 items-center gap-1.5 rounded-vb-sm bg-vb-accent px-3 text-[12px] font-medium text-[var(--accent-contrast,#0d0d0d)] transition-opacity hover:opacity-90 disabled:opacity-50"
              >
                {saving ? <Loader2 size={13} className="animate-spin" /> : null}
                {saving ? "保存中…" : "保存"}
                <span className="text-[10px] opacity-70">Ctrl+S</span>
              </button>
              <button
                type="button"
                onClick={use_for_task}
                className="h-7 rounded-vb-sm border border-vb-border-strong px-3 text-[12px] text-vb-text transition-colors hover:bg-vb-surface-hover"
              >
                用规格创建任务
              </button>
              {editor.id != null ? (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void remove()}
                  className={cn(
                    "ml-auto inline-flex h-7 items-center gap-1 rounded-vb-sm border px-2.5 text-[12px] transition-colors disabled:opacity-50",
                    confirm_delete
                      ? "border-vb-error text-vb-error hover:bg-[var(--st-error-tint)]"
                      : "border-vb-border text-vb-text-3 hover:text-vb-error",
                  )}
                >
                  <Trash2 size={12} />
                  {confirm_delete ? "确认删除" : "删除"}
                </button>
              ) : null}
            </div>
            {confirm_delete ? (
              <p className="m-0 text-[11px] text-vb-text-3">
                再点一次「确认删除」才会真正删除；返回列表可取消。
              </p>
            ) : null}
            <p className="m-0 text-[11px] text-vb-text-3">
              保存后可在列表里继续编辑；「用规格创建任务」只会填入输入条，不会自动发送。
            </p>
          </div>
        ) : loading ? (
          <div className="flex items-center gap-2 px-3 py-4 text-[12px] text-vb-text-3">
            <Loader2 size={14} className="animate-spin" />
            正在读取规格文档…
          </div>
        ) : error ? (
          <div className="m-3 rounded-vb-md border border-vb-border bg-vb-surface px-3 py-3">
            <p className="m-0 mb-2 text-[12px] text-vb-error">{error}</p>
            <button
              type="button"
              onClick={() => void load()}
              className="h-7 rounded-vb-sm border border-vb-border px-2.5 text-[12px] text-vb-text-2 hover:bg-vb-surface-hover"
            >
              重试
            </button>
          </div>
        ) : !specs.length ? (
          <div className="px-4 py-8 text-center">
            <p className="m-0 mb-1 text-[13px] text-vb-text-2">还没有规格文档</p>
            <p className="m-0 mb-3 text-[12px] leading-relaxed text-vb-text-3">
              把需求、设计、任务写成一份规格，执行前先对齐思路。
            </p>
            <button
              type="button"
              onClick={start_new}
              className="h-7 rounded-vb-sm border border-vb-border-strong px-3 text-[12px] text-vb-text hover:bg-vb-surface-hover"
            >
              新建第一份规格
            </button>
          </div>
        ) : (
          <ul className="m-0 flex list-none flex-col gap-1 p-2">
            {specs.map((spec) => (
              <li key={spec.id}>
                <button
                  type="button"
                  onClick={() => start_edit(spec)}
                  className="flex w-full flex-col gap-0.5 rounded-vb-md border border-transparent bg-vb-surface px-3 py-2 text-left transition-colors hover:border-vb-border-strong hover:bg-vb-surface-hover"
                >
                  <div className="flex w-full items-center gap-2">
                    <span className="min-w-0 flex-1 truncate text-[12.5px] font-medium text-vb-text">
                      {spec.title}
                    </span>
                    <span className="shrink-0 text-[10.5px] tabular-nums text-vb-text-3">
                      {format_datetime(spec.updated_at, "—")}
                    </span>
                  </div>
                  <span className="w-full truncate text-[11px] text-vb-text-3">
                    {preview_text(spec) || "（未填写内容）"}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

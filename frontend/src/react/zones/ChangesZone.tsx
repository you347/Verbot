/**
 * 任务变更证据面板（React 区域 · 步骤 3-5）。
 *
 * 与迁移前 ChangeEvidencePanel.vue 一一对应，四态：
 *   loading / error（503 或网络失败，外露原因 + 重试）/ none（reason_code 说明原因）/
 *   snapshot（checkpoint 列表 → 详情 → 单文件下钻）/ steps（只有写工具触碰记录，无 Diff）。
 *
 * 真实性约束：所有计数、时间、diff 文本都直接来自接口；二进制只显示摘要；
 * 不伪造 diff、不把 outputs 当变更、不把不可达伪装成「没有变更」。
 * 该组件既用于右栏「代码变更」标签，也用于任务追踪的证据层（保持同一口径）。
 */
import { useEffect, useRef, useState } from "react";
import { cn } from "@beui/lib/utils";
import { format_datetime } from "@/utils/format";
import { ApiError } from "@/api/request";
import {
  CHANGE_CONTEXT_LINES_DEFAULT,
  CHANGE_MAX_CHARS_DEFAULT,
  CHANGES_LIMIT_DEFAULT,
  CHANGE_EVIDENCE_UNAVAILABLE_CODE,
  getTaskChangeSet,
  getTaskChanges,
  is_valid_task_id,
  type ChangeCheckpoint,
  type ChangeFile,
  type ChangeReasonCode,
  type TaskChangeSet,
  type TaskChangesSummary,
} from "@/api/changeEvidence";

export interface ChangesZoneProps {
  task_id: number;
  /** 徽标计数（snapshot=checkpoint 数，steps=触碰文件数，其余 0） */
  onCount?: (count: number) => void;
}

type Phase = "loading" | "error" | "snapshot" | "steps" | "none";

const ERROR_REASON_FALLBACK = "变更证据加载失败，可重试";

function reason_text(code?: ChangeReasonCode | null, snapshot_enabled = true): string {
  switch (code) {
    case "snapshot_disabled":
      return "工作区快照未启用，也没有写工具触碰文件的记录。";
    case "no_checkpoint":
      return "没有任何工作区快照 checkpoint，也没有写工具触碰文件的记录。";
    case "no_write_steps":
      return "本次任务没有写入步骤，未产生变更。";
    default:
      return snapshot_enabled
        ? "本次任务没有变更证据。"
        : "工作区快照未启用，本次任务没有变更证据。";
  }
}

function describe_error(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    if (
      error.code === CHANGE_EVIDENCE_UNAVAILABLE_CODE ||
      error.code === 503
    ) {
      return "证据暂不可用，可重试（快照服务不可达）";
    }
    return error.message || fallback;
  }
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

/** checkpoint 短码：保留 cp_ 前缀语义，取尾部 8 位做稳定短标识 */
function short_code(id: string): string {
  const tail = id.replace(/^cp_/, "");
  return tail.length > 8 ? tail.slice(-8) : tail;
}

function fmt_time(value: string | null | undefined): string {
  return format_datetime(value, "—");
}

const CHANGE_TYPE_LABEL: Record<string, string> = {
  added: "新增",
  modified: "修改",
  deleted: "删除",
};

function change_type_label(type: string): string {
  return CHANGE_TYPE_LABEL[type] ?? type ?? "—";
}

function size_text(file: ChangeFile): string {
  if (file.before_size === file.after_size) return `${file.after_size} B`;
  return `${file.before_size} → ${file.after_size} B`;
}

/** 默认选中最新 checkpoint（created_at 降序；接口顺序不作假设） */
function latest_checkpoint_id(checkpoints: ChangeCheckpoint[]): string {
  const list = checkpoints.slice().sort((a, b) => {
    const ta = Date.parse(a.created_at) || 0;
    const tb = Date.parse(b.created_at) || 0;
    return tb - ta;
  });
  return list[0]?.checkpoint_id ?? "";
}

interface DiffLine {
  text: string;
  cls: string;
}

const DIFF_CLASS: Record<string, string> = {
  add: "text-vb-done",
  del: "text-vb-error",
  hunk: "text-vb-waiting",
  meta: "text-vb-text-3",
  ctx: "",
};

export default function ChangesZone({ task_id, onCount }: ChangesZoneProps) {
  const [phase, set_phase] = useState<Phase>("loading");
  const [summary, set_summary] = useState<TaskChangesSummary | null>(null);
  const [error_text, set_error_text] = useState("");
  const [error_code, set_error_code] = useState<number | null>(null);
  const [selected_id, set_selected_id] = useState("");
  const [detail, set_detail] = useState<TaskChangeSet | null>(null);
  const [detail_loading, set_detail_loading] = useState(false);
  const [detail_error, set_detail_error] = useState("");
  const [drill_path, set_drill_path] = useState("");
  const summary_seq = useRef(0);
  const detail_seq = useRef(0);

  function clear_detail(): void {
    set_selected_id("");
    set_detail(null);
    set_detail_loading(false);
    set_detail_error("");
    set_drill_path("");
    detail_seq.current += 1;
  }

  async function load_detail(path: string, checkpoint_id: string = selected_id): Promise<void> {
    if (!checkpoint_id) return;
    const seq = ++detail_seq.current;
    set_detail_loading(true);
    set_detail_error("");
    try {
      const data = await getTaskChangeSet(task_id, checkpoint_id, {
        contextLines: CHANGE_CONTEXT_LINES_DEFAULT,
        ...(path ? { path } : {}),
      });
      if (seq !== detail_seq.current) return;
      set_detail(data);
      set_drill_path(path);
    } catch (error) {
      if (seq !== detail_seq.current) return;
      set_detail_error(describe_error(error, "Diff 读取失败，可重试"));
    } finally {
      if (seq === detail_seq.current) set_detail_loading(false);
    }
  }

  /** 选中 checkpoint：先清空旧 Diff，再拉聚合详情 */
  function select_checkpoint(checkpoint_id: string): void {
    if (!checkpoint_id) return;
    set_selected_id(checkpoint_id);
    set_detail(null);
    set_detail_error("");
    set_drill_path("");
    void load_detail("", checkpoint_id);
  }

  /** 读取摘要：决定四态；snapshot 时自动选中最新 checkpoint 并拉详情 */
  async function load(): Promise<void> {
    clear_detail();
    if (!is_valid_task_id(task_id)) {
      set_summary(null);
      set_phase("none");
      set_error_text("");
      set_error_code(null);
      onCount?.(0);
      return;
    }

    set_phase("loading");
    set_summary(null);
    set_error_text("");
    set_error_code(null);
    onCount?.(0);
    const seq = ++summary_seq.current;

    try {
      const data = await getTaskChanges(task_id, { limit: CHANGES_LIMIT_DEFAULT });
      if (seq !== summary_seq.current) return;
      set_summary(data);
      if (!data.available) {
        set_phase("none");
        onCount?.(0);
        return;
      }
      if (data.source === "snapshot") {
        if (!data.checkpoints.length) {
          // source=snapshot 但列表为空（被 run_id/limit 过滤干净）——明确空态，不造 checkpoint
          set_phase("none");
          onCount?.(0);
          return;
        }
        set_phase("snapshot");
        onCount?.(data.checkpoints.length);
        const first =
          latest_checkpoint_id(data.checkpoints) || data.checkpoints[0].checkpoint_id;
        if (first) select_checkpoint(first);
        return;
      }
      // steps 降级：只有触碰文件，没有 Diff
      set_phase("steps");
      onCount?.(data.touched_files.length);
    } catch (error) {
      if (seq !== summary_seq.current) return;
      set_phase("error");
      set_summary(null);
      set_error_code(error instanceof ApiError ? error.code : -1);
      set_error_text(describe_error(error, ERROR_REASON_FALLBACK));
      onCount?.(0);
    }
  }

  useEffect(() => {
    void load();
    // 只在任务切换时重新加载
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [task_id]);

  function drill(file: ChangeFile): void {
    if (!file.path) return;
    void load_detail(file.path);
  }

  function back_to_all(): void {
    if (!drill_path) return;
    void load_detail("");
  }

  function retry_detail(): void {
    void load_detail(drill_path);
  }

  /* ------------------------------ 派生数据 ------------------------------ */

  const checkpoints = summary?.checkpoints ?? [];
  const touched_files = summary?.touched_files ?? [];
  const selected_checkpoint =
    checkpoints.find((cp) => cp.checkpoint_id === selected_id) ?? null;

  const files = (() => {
    const list = detail?.files ?? [];
    if (!drill_path) return list;
    const hit = list.filter((file) => file.path === drill_path);
    return hit.length ? hit : list;
  })();

  const line_totals = (() => {
    let additions = 0;
    let deletions = 0;
    for (const file of detail?.files ?? []) {
      if (file.binary) continue;
      additions += Number(file.additions) || 0;
      deletions += Number(file.deletions) || 0;
    }
    return { additions, deletions };
  })();

  const drilled_file = drill_path
    ? (detail?.files.find((file) => file.path === drill_path) ?? null)
    : null;

  const diff_text = (() => {
    const set = detail;
    if (!set) return "";
    if (drill_path) {
      const file = set.files.find((item) => item.path === drill_path);
      // 二进制没有 unified diff：只显示后端摘要行，不拼造内容
      if (file) return file.binary ? "" : file.diff || "";
    }
    return set.diff || "";
  })();

  const diff_lines: DiffLine[] = (() => {
    if (!diff_text) return [];
    return diff_text.split("\n").map((line) => {
      let cls = "ctx";
      if (line.startsWith("+++") || line.startsWith("---")) cls = "meta";
      else if (line.startsWith("@@")) cls = "hunk";
      else if (line.startsWith("+")) cls = "add";
      else if (line.startsWith("-")) cls = "del";
      else if (line.startsWith("diff --git") || line.startsWith("index ")) cls = "meta";
      return { text: line, cls };
    });
  })();

  const diff_truncated =
    detail?.truncated === true || files.some((file) => file.diff_truncated);

  const steps_reason = (() => {
    const code = summary?.reason_code;
    if (code === "snapshot_disabled") return "工作区快照未启用";
    if (code === "no_checkpoint") return "没有可用的工作区快照 checkpoint";
    return "";
  })();

  const is_unavailable =
    error_code === CHANGE_EVIDENCE_UNAVAILABLE_CODE ||
    error_code === 503 ||
    error_code === -1;

  const meta_class = "m-0 text-[12px] tabular-nums text-vb-text-3";
  const empty_sub_class = "m-0 mb-1 text-[12px] leading-relaxed text-vb-text-3";
  const list_class = "m-0 flex list-none flex-col gap-1 p-0";
  const row_class =
    "flex w-full items-center gap-1.5 rounded-vb-sm border border-transparent bg-vb-surface-2 px-2 py-1.5 text-left text-[12px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover";
  const active_row_class = "border-vb-done bg-[var(--st-done-tint)] text-vb-text";
  const tag_class =
    "shrink-0 rounded-full bg-vb-surface-2 px-1.5 text-[11px] leading-[15px] text-vb-text-3";
  const path_class =
    "min-w-0 overflow-hidden text-ellipsis whitespace-nowrap font-vb-mono text-vb-text";

  return (
    <div
      className="flex flex-col gap-2.5 pt-3 text-[12px] text-vb-text-2"
      data-change-panel
      data-change-state={phase}
    >
      {phase === "loading" ? (
        <div className="py-2 text-vb-text-3" data-change-loading>
          正在读取变更证据…
        </div>
      ) : phase === "error" ? (
        <div
          className="flex flex-col gap-1.5 rounded-vb-md border border-[color-mix(in_srgb,var(--st-error)_40%,transparent)] bg-[var(--st-error-tint)] p-2.5"
          data-change-error
        >
          <p className="m-0 text-[12px] font-medium text-vb-error">变更证据暂不可用</p>
          <p className="m-0 leading-relaxed text-vb-text">{error_text}</p>
          {is_unavailable ? (
            <p className="m-0 leading-relaxed text-vb-text-3">
              快照证据服务（Python）当前不可达；这不代表「没有变更」，可稍后重试。
            </p>
          ) : null}
          <button
            type="button"
            data-change-retry
            onClick={() => void load()}
            className="self-start rounded-vb-sm border border-vb-border bg-vb-surface-2 px-2.5 py-1 text-[12px] text-vb-text transition-colors hover:bg-vb-surface-hover"
          >
            重试
          </button>
        </div>
      ) : phase === "none" ? (
        <div className="py-4" data-change-none>
          <p className="m-0 mb-1.5 text-[13px] text-vb-text-2">本次任务没有变更证据</p>
          <p className={empty_sub_class}>
            {reason_text(summary?.reason_code, summary?.snapshot_enabled ?? true)}
          </p>
          <p className={empty_sub_class}>产物文件（outputs）属于产物而非变更，不在此处展示。</p>
        </div>
      ) : phase === "steps" ? (
        <div className="flex flex-col gap-2.5" data-change-steps>
          <p
            className="m-0 rounded-vb-sm border-l-2 border-vb-waiting bg-[var(--st-waiting-tint)] px-2.5 py-2 leading-relaxed text-vb-text"
            data-change-steps-note
          >
            仅记录触碰文件，未启用工作区快照，无法给出内容 Diff
          </p>
          {steps_reason ? (
            <p className="m-0 px-0 text-[12px] text-vb-text-3">原因：{steps_reason}</p>
          ) : null}
          <p className={meta_class}>
            {touched_files.length} 个触碰文件
            {summary?.truncated ? " · 列表已截断" : ""}
          </p>

          {!touched_files.length ? (
            <p className={empty_sub_class}>没有写工具触碰文件的记录。</p>
          ) : (
            <ul className={list_class} data-change-touched>
              {touched_files.map((row) => (
                <li
                  key={`touched-${row.step_order}-${row.path}-${row.tool}`}
                  className="flex items-center gap-1.5 rounded-vb-sm bg-vb-surface-2 px-2 py-1.5"
                  data-change-touched-file
                >
                  <span className={path_class} title={row.path}>
                    {row.path}
                  </span>
                  <span className={tag_class}>{row.tool || "—"}</span>
                  <span className={tag_class}>step {row.step_order}</span>
                  <span className={cn(tag_class, "ml-auto")}>{row.status || "—"}</span>
                </li>
              ))}
            </ul>
          )}
          <p className={cn(empty_sub_class, "mb-0")}>
            未启用工作区快照（ag_snapshot_enabled），这里只证明「哪些文件被写工具触碰过」。
          </p>
        </div>
      ) : (
        <div className="flex flex-col gap-2.5" data-change-snapshot>
          <p className={meta_class}>
            {checkpoints.length} 个快照 checkpoint
            {summary?.truncated ? " · 仅显示最近部分" : ""}
          </p>

          <ul className={list_class} data-change-checkpoints>
            {checkpoints.map((cp) => {
              const active = cp.checkpoint_id === selected_id;
              return (
                <li key={cp.checkpoint_id}>
                  <button
                    type="button"
                    aria-pressed={active}
                    title={cp.checkpoint_id}
                    data-change-checkpoint={cp.checkpoint_id}
                    onClick={() => select_checkpoint(cp.checkpoint_id)}
                    className={cn(row_class, active && active_row_class)}
                  >
                    <span className="shrink-0 font-vb-mono text-vb-text">
                      cp_{short_code(cp.checkpoint_id)}
                    </span>
                    <span className="shrink-0 tabular-nums text-vb-text-3">
                      {fmt_time(cp.created_at)}
                    </span>
                    <span className="shrink-0 tabular-nums text-vb-text-3">
                      {cp.file_count} 文件
                    </span>
                    <span className="min-w-0 flex-1 truncate tabular-nums text-vb-text-3">
                      +{cp.change_counts?.added ?? 0} ~{cp.change_counts?.modified ?? 0} −
                      {cp.change_counts?.deleted ?? 0}
                    </span>
                    <span className={tag_class}>
                      {cp.status === "partial" ? "部分" : "完整"}
                    </span>
                    {cp.reverted_at ? <span className={tag_class}>已回滚</span> : null}
                  </button>
                </li>
              );
            })}
          </ul>

          {detail_loading ? (
            <div className="py-2 text-vb-text-3" data-change-detail-loading>
              正在读取 Diff…
            </div>
          ) : null}

          {detail_error ? (
            <div
              className="flex flex-col gap-1.5 rounded-vb-md border border-[color-mix(in_srgb,var(--st-error)_40%,transparent)] bg-[var(--st-error-tint)] p-2.5"
              data-change-detail-error
            >
              <p className="m-0 leading-relaxed text-vb-text">{detail_error}</p>
              <button
                type="button"
                data-change-detail-retry
                onClick={retry_detail}
                className="self-start rounded-vb-sm border border-vb-border bg-vb-surface-2 px-2.5 py-1 text-[12px] text-vb-text transition-colors hover:bg-vb-surface-hover"
              >
                重试
              </button>
            </div>
          ) : null}

          {detail ? (
            <>
              <div className="flex items-center gap-2" data-change-detail>
                <span className="text-vb-text-3">{fmt_time(detail.created_at)}</span>
                {selected_checkpoint ? (
                  <span className="text-vb-text-3">{selected_checkpoint.file_count} 文件</span>
                ) : null}
                <span className="tabular-nums text-vb-text-3" data-change-line-totals>
                  +{line_totals.additions} −{line_totals.deletions} 行
                </span>
                {selected_checkpoint && !selected_checkpoint.diff_available ? (
                  <span className={tag_class}>该快照无 Diff</span>
                ) : null}
              </div>

              {/* 文件列表：点文件按 path 下钻 */}
              <ul className={list_class} data-change-files>
                {files.map((file) => {
                  const active = drill_path === file.path;
                  return (
                    <li key={`file-${file.path}`}>
                      <button
                        type="button"
                        data-change-file={file.path}
                        title={file.path}
                        onClick={() => drill(file)}
                        className={cn(row_class, active && active_row_class)}
                      >
                        <span
                          className={cn(
                            "shrink-0 rounded-vb-sm bg-vb-surface-2 px-1.5 text-[11px] leading-[15px] text-vb-text-3",
                            file.change_type === "added" && "text-vb-done",
                            file.change_type === "deleted" && "text-vb-error",
                          )}
                        >
                          {change_type_label(file.change_type)}
                        </span>
                        <span className={cn(path_class, "flex-1")}>{file.path}</span>
                        {file.binary ? (
                          <span className={tag_class}>二进制</span>
                        ) : (
                          <span className="shrink-0 tabular-nums text-vb-text-3">
                            +{file.additions} −{file.deletions}
                          </span>
                        )}
                        <span className="ml-auto shrink-0 text-[11px] text-vb-text-3">
                          {size_text(file)}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
              {!files.length ? <p className={empty_sub_class}>该快照没有变更文件。</p> : null}

              <div className="flex items-center justify-between gap-2">
                <span className="text-vb-text-3">
                  {drill_path ? "单文件 Diff" : "聚合 Diff"}
                  {drill_path ? (
                    <code className="ml-1 font-vb-mono text-vb-text-2">{drill_path}</code>
                  ) : null}
                </span>
                {drill_path ? (
                  <button
                    type="button"
                    data-change-back
                    onClick={back_to_all}
                    className="p-0 text-[12px] text-vb-done hover:underline"
                  >
                    返回全部
                  </button>
                ) : null}
              </div>

              {diff_truncated ? (
                <p
                  className="m-0 rounded-vb-sm bg-[var(--st-waiting-tint)] px-2 py-1.5 text-[11px] leading-relaxed text-vb-waiting"
                  data-change-truncated
                >
                  Diff 已按上限截断（max_chars={CHANGE_MAX_CHARS_DEFAULT}），仅显示上限以内的内容。
                </p>
              ) : null}

              {/* 二进制：只有后端摘要（大小/hash），不渲染伪 Diff */}
              {drilled_file?.binary ? (
                <div
                  className="rounded-vb-md border border-dashed border-vb-border-strong px-2.5 py-2"
                  data-change-binary
                >
                  <p className="m-0 mb-1 text-[12px] text-vb-text-2">二进制文件，仅显示摘要</p>
                  <p className="m-0 break-all font-vb-mono text-[11px] leading-relaxed text-vb-text-3">
                    {drilled_file.path} · {size_text(drilled_file)}
                  </p>
                  {drilled_file.diff ? (
                    <p className="m-0 break-all font-vb-mono text-[11px] leading-relaxed text-vb-text-3">
                      {drilled_file.diff}
                    </p>
                  ) : null}
                </div>
              ) : diff_lines.length ? (
                <pre
                  className="m-0 max-h-80 overflow-auto whitespace-pre rounded-vb-md border border-vb-border bg-vb-bg px-2.5 py-2 font-vb-mono text-[11px] leading-[1.55] text-vb-text-2"
                  data-change-diff
                >
                  <code>
                    {diff_lines.map((line, index) => (
                      <span
                        key={`diff-${index}`}
                        className={cn("block", DIFF_CLASS[line.cls])}
                      >
                        {line.text}
                      </span>
                    ))}
                  </code>
                </pre>
              ) : (
                <p className={empty_sub_class} data-change-diff-empty>
                  该选择没有可展示的 Diff 文本。
                </p>
              )}
            </>
          ) : null}
        </div>
      )}
    </div>
  );
}

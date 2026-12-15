/**
 * 助手消息的块模型与解析工具。
 *
 * 后端协议不变：内容仍是一条 markdown 字符串，可能夹带带语言标记的代码围栏。
 * 这里把 ```` ```diff ```` / ```` ```terminal ```` 围栏解析成结构化块，保证它们
 * 渲染在发生的位置，而不是全部堆到消息末尾；`metadata.blocks` 存在时优先使用。
 */

export interface DiffLine {
  type: "add" | "del" | "context";
  oldLine?: number;
  newLine?: number;
  content: string;
}

export interface ArtifactFile {
  path: string;
  line?: number;
  added: number;
  removed: number;
}

export type Block =
  | { kind: "markdown"; text: string }
  | { kind: "terminal"; command: string; output: string; exitCode?: number }
  | { kind: "diff"; path: string; language: string; lines: DiffLine[] }
  | { kind: "artifacts"; files: ArtifactFile[] };

export interface ParsedMessage {
  blocks: Block[];
  artifacts: ArtifactFile[];
}

const FILE_EXTENSIONS = new Set([
  "ts", "tsx", "js", "jsx", "mjs", "cjs", "vue", "json", "jsonc", "md", "markdown",
  "css", "scss", "less", "html", "htm", "py", "java", "kt", "go", "rs", "rb", "php",
  "c", "cc", "cpp", "h", "hpp", "cs", "swift", "yml", "yaml", "toml", "xml", "svg",
  "sql", "sh", "bash", "zsh", "ps1", "bat", "cmd", "txt", "lock", "env", "ini",
  "conf", "gradle", "properties", "proto", "graphql", "dockerfile",
]);

export interface FilePathMatch {
  path: string;
  line?: number;
}

/**
 * 判断一段行内代码是否是文件路径；支持 `path:line` 与 `path:line:col`。
 * 明确排除 URL、含空白的命令/表达式。
 */
export function match_file_path(raw: string): FilePathMatch | null {
  const text = raw.trim();
  if (!text || /\s/.test(text)) return null;
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) return null;
  if (/[`"'()[\]{}<>=!|&;*?]/.test(text)) return null;

  let path = text;
  let line: number | undefined;
  const line_match = text.match(/^(.*?):(\d+)(?::\d+)?$/);
  if (line_match) {
    path = line_match[1];
    line = Number(line_match[2]);
  }
  if (!path) return null;
  if (/^[a-z][a-z0-9+.-]*:$/i.test(path)) return null; // 浏览器协议前缀

  const base = path.split(/[\\/]/).pop() ?? "";
  const dot = base.lastIndexOf(".");
  const ext = dot > 0 ? base.slice(dot + 1).toLowerCase() : "";

  const has_separator = /[\\/]/.test(path);
  const relative = /^\.{1,2}[\\/]/.test(path);
  const bare_file = FILE_EXTENSIONS.has(ext) || (line != null && ext.length > 0);
  if (!has_separator && !relative && !bare_file) return null;
  if (has_separator && !base) return null;
  // `a/b` 这类没有点号且无行号的文本不当作文件
  if (has_separator && !dot && line == null && !/(^|[\\/])[A-Za-z0-9_-]+$/.test(path)) return null;

  return line != null ? { path, line } : { path };
}

function normalize_diff_type(value: unknown): DiffLine["type"] {
  const raw = String(value ?? "").toLowerCase();
  if (raw === "add" || raw === "added" || raw === "+") return "add";
  if (raw === "del" || raw === "remove" || raw === "removed" || raw === "-") return "del";
  return "context";
}

function normalize_diff_lines(input: unknown): DiffLine[] {
  if (!Array.isArray(input)) return [];
  return input.map((item) => {
    const row = (item ?? {}) as Record<string, unknown>;
    const line: DiffLine = {
      type: normalize_diff_type(row.type ?? row.kind),
      content: String(row.content ?? row.text ?? ""),
    };
    const old_line = row.oldLine ?? row.old_line ?? row.left_no;
    const new_line = row.newLine ?? row.new_line ?? row.right_no;
    if (typeof old_line === "number") line.oldLine = old_line;
    if (typeof new_line === "number") line.newLine = new_line;
    return line;
  });
}

/** 解析 unified diff 文本为行模型（供任务变更接口的 files[].diff 映射复用） */
export function parse_unified_diff_text(text: string): DiffLine[] {
  const source = String(text ?? "").replace(/\r\n/g, "\n");
  if (!source.trim()) return [];
  return parse_unified_diff(source.split("\n")).lines;
}

function parse_unified_diff(body: string[]): { path: string; lines: DiffLine[] } {
  let path = "";
  const lines: DiffLine[] = [];
  let old_no = 1;
  let new_no = 1;

  for (const raw of body) {
    if (raw.startsWith("diff --git ")) {
      const match = raw.match(/ b\/(.+)$/);
      if (match && !path) path = match[1].trim();
      continue;
    }
    if (raw.startsWith("+++ ")) {
      const candidate = raw.slice(4).replace(/^b\//, "").split("\t")[0].trim();
      if (candidate && candidate !== "/dev/null") path = candidate;
      continue;
    }
    if (raw.startsWith("--- ")) continue;
    if (raw.startsWith("@@")) {
      const match = raw.match(/@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@/);
      if (match) {
        old_no = Number(match[1]);
        new_no = Number(match[2]);
      }
      continue;
    }
    if (raw.startsWith("\\")) continue;
    if (raw.startsWith("+")) {
      lines.push({ type: "add", newLine: new_no++, content: raw.slice(1) });
      continue;
    }
    if (raw.startsWith("-")) {
      lines.push({ type: "del", oldLine: old_no++, content: raw.slice(1) });
      continue;
    }
    lines.push({ type: "context", oldLine: old_no++, newLine: new_no++, content: raw.slice(1) });
  }
  return { path: path || "变更文件", lines };
}

function parse_terminal_block(body: string[]): { command: string; output: string; exitCode?: number } {
  const lines = [...body];
  let exit_code: number | undefined;
  while (lines.length) {
    const tail = lines[lines.length - 1]?.trim() ?? "";
    const match = tail.match(/^exit(?:\s*code)?[:\s]+(-?\d+)$/i);
    if (!match) break;
    exit_code = Number(match[1]);
    lines.pop();
  }
  // 去掉首尾空行
  while (lines.length && !lines[0].trim()) lines.shift();
  while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
  if (!lines.length) return { command: "", output: "", exitCode: exit_code };

  let command = "";
  let start = 0;
  const prompt = lines[0].match(/^\s*[$>]\s+(.*)$/);
  if (prompt) {
    command = prompt[1].trim();
    start = 1;
  } else {
    command = lines[0].trim();
    start = 1;
  }
  return {
    command,
    output: lines.slice(start).join("\n").trim(),
    exitCode: exit_code,
  };
}

function extract_metadata_blocks(metadata?: Record<string, unknown>): Block[] | null {
  const raw = metadata?.blocks;
  if (!Array.isArray(raw)) return null;
  const blocks: Block[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const row = item as Record<string, unknown>;
    const kind = String(row.kind ?? "");
    if (kind === "markdown") {
      blocks.push({ kind: "markdown", text: String(row.text ?? "") });
    } else if (kind === "terminal") {
      blocks.push({
        kind: "terminal",
        command: String(row.command ?? ""),
        output: String(row.output ?? ""),
        exitCode:
          typeof row.exitCode === "number"
            ? row.exitCode
            : typeof row.exit_code === "number"
              ? (row.exit_code as number)
              : undefined,
      });
    } else if (kind === "diff") {
      blocks.push({
        kind: "diff",
        path: String(row.path ?? "变更文件"),
        language: String(row.language ?? "diff"),
        lines: normalize_diff_lines(row.lines),
      });
    } else if (kind === "artifacts") {
      blocks.push({ kind: "artifacts", files: normalize_metadata_artifacts(row.files) });
    }
  }
  return blocks.length ? blocks : null;
}

function normalize_metadata_artifacts(input: unknown): ArtifactFile[] {
  if (!Array.isArray(input)) return [];
  const out: ArtifactFile[] = [];
  for (const item of input) {
    if (!item || typeof item !== "object") continue;
    const row = item as Record<string, unknown>;
    const path = String(row.path ?? "");
    if (!path) continue;
    const file: ArtifactFile = {
      path,
      added: Number(row.added ?? 0) || 0,
      removed: Number(row.removed ?? 0) || 0,
    };
    if (typeof row.line === "number") file.line = row.line;
    out.push(file);
  }
  return out;
}

/** 把 markdown 正文按围栏拆成结构化块；未闭合围栏在流式阶段直接缓冲。 */
function parse_content_blocks(content: string, streaming: boolean): Block[] {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: Block[] = [];
  let markdown: string[] = [];

  const flush = () => {
    const text = markdown.join("\n").replace(/^\n+|\n+$/g, "");
    if (text.trim()) blocks.push({ kind: "markdown", text });
    markdown = [];
  };

  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const fence = line.match(/^```\s*([\w+#.-]*)\s*$/);
    if (!fence) {
      markdown.push(line);
      i++;
      continue;
    }
    const lang = (fence[1] || "").toLowerCase();
    const body: string[] = [];
    let j = i + 1;
    let closed = false;
    while (j < lines.length) {
      if (/^```\s*$/.test(lines[j])) {
        closed = true;
        break;
      }
      body.push(lines[j]);
      j++;
    }
    if (!closed) {
      // 流式：结构未闭合，先缓冲（下一次 delta 到达时再提交）
      if (streaming) break;
      // 非流式：按普通代码围栏交给 markdown 渲染
      markdown.push(...lines.slice(i));
      break;
    }
    if (lang === "diff") {
      flush();
      const parsed = parse_unified_diff(body);
      blocks.push({ kind: "diff", path: parsed.path, language: "diff", lines: parsed.lines });
    } else if (lang === "terminal" || lang === "shell-session") {
      flush();
      blocks.push({ kind: "terminal", ...parse_terminal_block(body) });
    } else {
      markdown.push(...lines.slice(i, j + 1));
    }
    i = j + 1;
  }
  flush();
  return blocks;
}

/** 从 diff 块与 metadata 汇总产物文件列表（按出现顺序去重）。 */
function collect_artifacts(
  blocks: Block[],
  metadata?: Record<string, unknown>,
  changes_artifacts?: readonly ArtifactFile[]
): ArtifactFile[] {
  const map = new Map<string, ArtifactFile>();
  const merge = (file: ArtifactFile) => {
    const existing = map.get(file.path);
    if (existing) {
      existing.added += file.added;
      existing.removed += file.removed;
      if (file.line != null && existing.line == null) existing.line = file.line;
    } else {
      map.set(file.path, { ...file });
    }
  };

  for (const block of blocks) {
    if (block.kind === "diff") {
      const added = block.lines.filter((line) => line.type === "add").length;
      const removed = block.lines.filter((line) => line.type === "del").length;
      merge({ path: block.path, added, removed });
    } else if (block.kind === "artifacts") {
      for (const file of block.files) merge(file);
    }
  }
  for (const file of normalize_metadata_artifacts(metadata?.artifacts)) merge(file);

  // 后端任务变更证据（GET /tasks/{id}/changes）映射的产物：按路径覆盖本地的增删计数，
  // 本地已识别路径（如 diff 块）保留原定位行与顺序，未出现过的追加到末尾。
  if (changes_artifacts?.length) {
    for (const file of changes_artifacts) {
      if (!file.path) continue;
      const existing = map.get(file.path);
      if (existing) {
        existing.added = file.added;
        existing.removed = file.removed;
        if (existing.line == null && file.line != null) existing.line = file.line;
      } else {
        map.set(file.path, { ...file });
      }
    }
  }
  return [...map.values()];
}

export function parse_message_blocks(
  content: string,
  metadata?: Record<string, unknown>,
  streaming = false,
  changes_artifacts?: readonly ArtifactFile[]
): ParsedMessage {
  const source = streaming ? buffer_streaming_markdown(content) : content;
  const meta_blocks = extract_metadata_blocks(metadata);
  const content_blocks = meta_blocks
    ? [...meta_blocks]
    : parse_content_blocks(String(source ?? ""), streaming);
  const artifacts = collect_artifacts(content_blocks, metadata, changes_artifacts);
  // metadata.blocks 里如果已经带了 artifacts 块，把后端映射结果写回该块，避免重复追加
  let artifacts_replaced = false;
  const blocks: Block[] = [];
  for (const block of content_blocks) {
    if (block.kind !== "artifacts") {
      blocks.push(block);
      continue;
    }
    if (artifacts_replaced) continue;
    artifacts_replaced = true;
    blocks.push({ kind: "artifacts", files: artifacts });
  }
  if (!artifacts_replaced) {
    blocks.push({ kind: "artifacts", files: artifacts });
  }
  return { blocks, artifacts };
}

/**
 * 流式阶段只提交结构已闭合的片段：
 *   - 未闭合的代码围栏整段缓冲；
 *   - 末尾未闭合的表格（不足表头 + 分隔线 + 完整行）也先缓冲；
 * 纯段落不受影响，仍可边到边渲染。
 */
export function buffer_streaming_markdown(text: string): string {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let in_fence = false;
  let fence_start = -1;
  for (let i = 0; i < lines.length; i++) {
    if (/^```/.test(lines[i])) {
      if (!in_fence) {
        in_fence = true;
        fence_start = i;
      } else {
        in_fence = false;
        fence_start = -1;
      }
    }
  }
  let visible = in_fence && fence_start >= 0 ? lines.slice(0, fence_start) : [...lines];

  // 末尾表格缓冲：只有“表头 + 分隔线 + 至少一行完整行（以 | 收尾）”才提交
  let table_start = visible.length;
  while (table_start > 0) {
    const line = visible[table_start - 1] ?? "";
    if (line.includes("|") && line.trim().length > 0) table_start--;
    else break;
  }
  if (table_start < visible.length) {
    const table = visible.slice(table_start);
    const last = (table[table.length - 1] ?? "").trim();
    const closed = table.length >= 3 && /\|\s*$/.test(last);
    if (!closed) visible = visible.slice(0, table_start);
  }
  return visible.join("\n");
}

/** 分拆 URL 末尾标点，用于裸链接识别 */
export function strip_url_trailing(raw: string): string {
  return raw.replace(/[.,;:!?]+$/, "");
}

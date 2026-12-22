/**
 * 模型管理（React 版）：添加多个模型、独立启停、删除。
 *
 * 口径与原 Models.vue 一致：
 *   - 一把 API Key 可挂多个模型；同一 Key 下模型名唯一，建后不可改；
 *   - 停用后不可被 Agent 选中/派发，但设置页仍可见（include_inactive=true）；
 *   - 被未删除 Agent 引用的模型不允许删除（后端 40301，页面提示先改绑）。
 *
 * 与 Vue 版的差异只在交互壳：ElMessage / ElMessageBox / el-dialog 换成 React 侧的
 * FeedbackHost + 自绘弹窗，业务请求与校验逻辑逐条照搬。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { listApiKeys, type ApiKey } from "@/api/auth";
import { ApiError } from "@/api/request";
import {
  createModel,
  deleteModel,
  listModels,
  updateModel,
  type ModelCreateRequest,
  type ModelItem,
  type ModelUpdateRequest,
} from "@/api/models";
import {
  FeedbackHost,
  confirm_action,
  toast_error,
  toast_success,
  toast_warning,
} from "@/react/ui/feedback";
import { cn } from "@beui/lib/utils";

type FormState = ModelCreateRequest & { is_active: boolean };

const EMPTY_FORM: FormState = {
  api_key_id: 0,
  model_name: "",
  display_name: "",
  base_url: "",
  supports_vision: false,
  enable_thinking: false,
  is_active: true,
  sort_order: 0,
};

export default function ModelsPage() {
  const [models, set_models] = useState<ModelItem[]>([]);
  const [api_keys, set_api_keys] = useState<ApiKey[]>([]);
  const [loading, set_loading] = useState(false);
  const [error, set_error] = useState("");

  const [dialog_open, set_dialog_open] = useState(false);
  const [mode, set_mode] = useState<"create" | "edit">("create");
  const [editing_id, set_editing_id] = useState<number | null>(null);
  const [saving, set_saving] = useState(false);
  const [form, set_form] = useState<FormState>(EMPTY_FORM);

  const key_alias_map = useMemo(() => {
    const map: Record<number, string> = {};
    for (const key of api_keys) map[key.id] = key.alias;
    return map;
  }, [api_keys]);

  const key_options = useMemo(
    () =>
      api_keys
        .filter((key) => key.is_active)
        .map((key) => ({ label: `${key.alias}（${key.key_mask}）`, value: key.id })),
    [api_keys],
  );

  const key_alias = useCallback(
    (api_key_id: number): string => key_alias_map[api_key_id] || `Key #${api_key_id}`,
    [key_alias_map],
  );

  const load_all = useCallback(async (): Promise<void> => {
    set_error("");
    set_loading(true);
    const [models_result, keys_result] = await Promise.allSettled([listModels(true), listApiKeys()]);
    if (models_result.status === "fulfilled") {
      set_models(models_result.value);
    } else {
      set_error(
        models_result.reason instanceof Error ? models_result.reason.message : "加载模型列表失败",
      );
    }
    set_api_keys(keys_result.status === "fulfilled" ? keys_result.value : []);
    set_loading(false);
  }, []);

  useEffect(() => {
    void load_all();
  }, [load_all]);

  function open_create(): void {
    set_mode("create");
    set_editing_id(null);
    set_form({ ...EMPTY_FORM, api_key_id: key_options[0]?.value ?? 0 });
    set_dialog_open(true);
  }

  function open_edit(row: ModelItem): void {
    set_mode("edit");
    set_editing_id(row.id);
    set_form({
      api_key_id: row.api_key_id,
      model_name: row.model_name,
      display_name: row.display_name,
      base_url: row.base_url ?? "",
      supports_vision: row.supports_vision,
      enable_thinking: row.enable_thinking,
      is_active: row.is_active,
      sort_order: row.sort_order,
    });
    set_dialog_open(true);
  }

  async function handle_save(): Promise<void> {
    if (mode === "create") {
      if (!form.api_key_id) {
        toast_warning("请选择归属的 API Key");
        return;
      }
      if (!form.model_name.trim() || !form.display_name.trim()) {
        toast_warning("模型名与展示名不能为空");
        return;
      }
      const payload: ModelCreateRequest = {
        api_key_id: form.api_key_id,
        model_name: form.model_name.trim(),
        display_name: form.display_name.trim(),
        supports_vision: form.supports_vision,
        enable_thinking: form.enable_thinking,
        is_active: form.is_active,
        sort_order: form.sort_order,
      };
      const base_url = (form.base_url ?? "").trim();
      if (base_url) payload.base_url = base_url;
      set_saving(true);
      try {
        await createModel(payload);
        toast_success("模型已添加");
        set_dialog_open(false);
        await load_all();
      } catch (err) {
        toast_error(err instanceof ApiError ? err.message : "添加模型失败");
      } finally {
        set_saving(false);
      }
      return;
    }

    if (editing_id == null) return;
    if (!form.display_name.trim()) {
      toast_warning("展示名不能为空");
      return;
    }
    const payload: ModelUpdateRequest = {
      display_name: form.display_name.trim(),
      supports_vision: form.supports_vision,
      enable_thinking: form.enable_thinking,
      is_active: form.is_active,
      sort_order: form.sort_order,
    };
    // 显式空串 → 清空自定义 URL（继承 Key）；有值 → 提交新值
    payload.base_url = (form.base_url ?? "").trim();
    set_saving(true);
    try {
      await updateModel(editing_id, payload);
      toast_success("模型已更新");
      set_dialog_open(false);
      await load_all();
    } catch (err) {
      toast_error(err instanceof ApiError ? err.message : "更新模型失败");
    } finally {
      set_saving(false);
    }
  }

  async function handle_toggle(row: ModelItem): Promise<void> {
    try {
      await updateModel(row.id, { is_active: !row.is_active });
      toast_success(row.is_active ? "已停用" : "已启用");
      await load_all();
    } catch (err) {
      toast_error(err instanceof ApiError ? err.message : "操作失败");
    }
  }

  async function handle_delete(row: ModelItem): Promise<void> {
    const ok = await confirm_action(
      `删除模型「${row.display_name}」后不可恢复；被 Agent 引用时需先更换模型。确定删除？`,
      { title: "删除模型", danger: true },
    );
    if (!ok) return;
    try {
      await deleteModel(row.id);
      toast_success("已删除");
      await load_all();
    } catch (err) {
      toast_error(err instanceof ApiError ? err.message : "删除失败");
    }
  }

  return (
    <div className="flex h-full flex-col overflow-hidden bg-vb-bg text-vb-text">
      <header className="flex min-h-[52px] flex-none items-center justify-between gap-4 border-b border-vb-border px-6 py-2.5">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h1 className="truncate text-[20px] font-semibold leading-tight tracking-[-0.01em]">模型管理</h1>
          <p className="truncate text-[13px] leading-snug text-vb-text-3">
            共 {models.length} 个模型 ·
            一把 API Key 可添加多个模型，智能体创建与聊天输入条从已启用模型中选择
          </p>
        </div>
        <div className="flex flex-none items-center gap-2">
          <button
            type="button"
            onClick={open_create}
            className="h-9 rounded-vb-md bg-vb-accent px-4 text-[13px] font-medium text-[var(--accent-contrast,#0d0d0d)] hover:opacity-90"
          >
            + 添加模型
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => void load_all()}
            className="h-9 rounded-vb-md border border-vb-border px-4 text-[13px] font-medium text-vb-text-2 hover:bg-vb-surface-hover disabled:opacity-50"
          >
            刷新
          </button>
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-[1080px] px-6 py-5">
          {error ? (
            <p
              role="status"
              className="mb-3 rounded-vb-md border border-vb-error bg-[var(--st-error-tint,rgba(255,90,71,0.12))] px-3 py-2 text-[13px] text-vb-error"
            >
              {error}
            </p>
          ) : null}

          {loading && !models.length ? (
            <div className="space-y-2">
              {Array.from({ length: 3 }).map((_, i) => (
                <div key={i} className="h-14 animate-pulse rounded-vb-lg bg-vb-surface" />
              ))}
            </div>
          ) : !models.length ? (
            <div className="rounded-vb-lg border border-vb-border bg-vb-surface p-10 text-center">
              <p className="text-[15px] text-vb-text">还没有添加模型</p>
              <p className="mt-1 text-[12.5px] text-vb-text-3">
                先到「设置 → 账号与安全 → 安全 → API Key 管理」添加一把 Key，再回来添加模型
              </p>
              <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
                <button
                  type="button"
                  onClick={open_create}
                  className="rounded-vb-md border border-vb-border-strong px-3 py-1.5 text-[12.5px] text-vb-text-2 hover:bg-vb-surface-hover"
                >
                  添加第一个模型
                </button>
                <a
                  href="/settings/account#security"
                  className="rounded-vb-md border border-vb-border px-3 py-1.5 text-[12.5px] text-vb-text-2 hover:bg-vb-surface-hover"
                >
                  去添加 API Key
                </a>
              </div>
            </div>
          ) : (
            <div className="overflow-hidden rounded-vb-lg border border-vb-border bg-vb-surface">
              <div className="grid min-h-[40px] grid-cols-[minmax(180px,1.4fr)_minmax(150px,1.1fr)_minmax(110px,0.8fr)_72px_minmax(180px,0.9fr)] items-center gap-3 bg-vb-surface-2 px-4 text-[12px] text-vb-text-3 max-[900px]:hidden">
                <span>模型</span>
                <span>服务商 / 归属 Key</span>
                <span>能力</span>
                <span>状态</span>
                <span className="text-right">操作</span>
              </div>

              {models.map((row) => (
                <div
                  key={row.id}
                  className="grid min-h-[56px] grid-cols-[minmax(180px,1.4fr)_minmax(150px,1.1fr)_minmax(110px,0.8fr)_72px_minmax(180px,0.9fr)] items-center gap-3 border-t border-vb-border px-4 py-2 max-[900px]:grid-cols-[minmax(140px,1.4fr)_minmax(120px,1fr)_64px] max-[900px]:gap-y-2"
                >
                  <span className={cn("flex min-w-0 flex-col gap-0.5", !row.is_active && "opacity-60")}>
                    <b className="truncate text-[14px] font-medium text-vb-text">
                      {row.display_name}
                    </b>
                    <code className="truncate font-vb-mono text-[12px] text-vb-text-3">
                      {row.model_name}
                    </code>
                  </span>

                  <span className="flex min-w-0 flex-col gap-1">
                    <span className="inline-flex h-5 items-center self-start rounded-full border border-vb-border px-2 text-[12px] text-vb-text-2">
                      {row.provider}
                    </span>
                    <span className="truncate text-[12px] text-vb-text-3">
                      {key_alias(row.api_key_id)}
                    </span>
                  </span>

                  <span className="flex flex-wrap items-center gap-1">
                    {row.supports_vision ? (
                      <span className="inline-flex h-5 items-center rounded-full bg-vb-accent-tint px-2 text-[12px] text-vb-text-2">
                        视觉
                      </span>
                    ) : null}
                    {row.enable_thinking ? (
                      <span className="inline-flex h-5 items-center rounded-full bg-vb-accent-tint px-2 text-[12px] text-vb-text-2">
                        思考
                      </span>
                    ) : null}
                    {!row.supports_vision && !row.enable_thinking ? (
                      <span className="inline-flex h-5 items-center rounded-full bg-vb-surface-2 px-2 text-[12px] text-vb-text-3">
                        通用
                      </span>
                    ) : null}
                  </span>

                  <span
                    className={cn(
                      "whitespace-nowrap text-[13px] font-medium",
                      row.is_active ? "text-vb-done" : "text-vb-text-3",
                    )}
                  >
                    {row.is_active ? "启用" : "停用"}
                  </span>

                  <span className="flex items-center justify-end gap-1 max-[900px]:col-span-3 max-[900px]:justify-start">
                    <button
                      type="button"
                      onClick={() => open_edit(row)}
                      className="h-7 rounded-vb-md border border-vb-border px-2.5 text-[12px] text-vb-text-2 hover:bg-vb-surface-hover"
                    >
                      编辑
                    </button>
                    <button
                      type="button"
                      onClick={() => void handle_toggle(row)}
                      className="h-7 rounded-vb-md border border-vb-border px-2.5 text-[12px] text-vb-text-2 hover:bg-vb-surface-hover"
                    >
                      {row.is_active ? "停用" : "启用"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handle_delete(row)}
                      className="h-7 rounded-vb-md border border-vb-border px-2.5 text-[12px] text-vb-error hover:bg-vb-surface-hover"
                    >
                      删除
                    </button>
                  </span>
                </div>
              ))}
            </div>
          )}

          <p className="mt-3 text-[12px] leading-relaxed text-vb-text-3">
            Base URL 留空表示继承归属 API Key；「透传思考模式」开启后，聊天与推理档都会把模型的思考内容透传给思考链（未开启时聊天档保持关闭）。
          </p>
        </div>
      </div>

      {/* 添加 / 编辑弹窗 */}
      {dialog_open ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div
            className="absolute inset-0 bg-black/45"
            onClick={() => (saving ? undefined : set_dialog_open(false))}
            aria-hidden="true"
          />
          <div className="relative w-[520px] max-w-[92vw] rounded-vb-xl border border-vb-border bg-vb-surface p-5">
            <h2 className="text-[15px] font-semibold text-vb-text">
              {mode === "edit" ? "编辑模型" : "添加模型"}
            </h2>

            <div className="mt-4 flex flex-col gap-3">
              {mode === "create" ? (
                <label className="flex flex-col gap-1.5">
                  <span className="text-[12.5px] text-vb-text-2">归属 API Key</span>
                  <select
                    value={form.api_key_id}
                    onChange={(e) => set_form({ ...form, api_key_id: Number(e.target.value) })}
                    className="h-9 rounded-vb-md border border-vb-border bg-vb-bg px-2.5 text-[13px] text-vb-text outline-none focus:border-vb-border-strong"
                  >
                    <option value={0}>选择 API Key</option>
                    {key_options.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
              ) : (
                <div className="flex flex-col gap-1.5">
                  <span className="text-[12.5px] text-vb-text-2">归属 API Key / 模型名（建后不可改）</span>
                  <span className="text-[13px] text-vb-text-2">
                    {key_alias(form.api_key_id)} ·{" "}
                    <code className="font-vb-mono">{form.model_name}</code>
                  </span>
                </div>
              )}

              {mode === "create" ? (
                <label className="flex flex-col gap-1.5">
                  <span className="text-[12.5px] text-vb-text-2">模型名（传给 LLM 的真实名称）</span>
                  <input
                    value={form.model_name}
                    maxLength={100}
                    placeholder="如 qwen3.8-flash"
                    onChange={(e) => set_form({ ...form, model_name: e.target.value })}
                    className="h-9 rounded-vb-md border border-vb-border bg-vb-bg px-2.5 text-[13px] text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-border-strong"
                  />
                </label>
              ) : null}

              <label className="flex flex-col gap-1.5">
                <span className="text-[12.5px] text-vb-text-2">展示名（界面显示）</span>
                <input
                  value={form.display_name}
                  maxLength={50}
                  placeholder="如 通义千问 Flash"
                  onChange={(e) => set_form({ ...form, display_name: e.target.value })}
                  className="h-9 rounded-vb-md border border-vb-border bg-vb-bg px-2.5 text-[13px] text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-border-strong"
                />
              </label>

              <label className="flex flex-col gap-1.5">
                <span className="text-[12.5px] text-vb-text-2">自定义 Base URL（可选，留空继承 Key）</span>
                <input
                  value={form.base_url ?? ""}
                  maxLength={200}
                  placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1"
                  onChange={(e) => set_form({ ...form, base_url: e.target.value })}
                  className="h-9 rounded-vb-md border border-vb-border bg-vb-bg px-2.5 text-[13px] text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-border-strong"
                />
              </label>

              <div className="mt-1 flex flex-col gap-3">
                {(
                  [
                    ["supports_vision", "支持图像输入（vision 档可用）"],
                    ["enable_thinking", "透传思考模式（聊天/推理；会增加延迟）"],
                    ["is_active", "启用（停用后不可被智能体选择）"],
                  ] as const
                ).map(([key, label]) => (
                  <label key={key} className="flex items-center gap-3 text-[13px] text-vb-text-2">
                    <button
                      type="button"
                      role="switch"
                      aria-checked={Boolean(form[key])}
                      onClick={() => set_form({ ...form, [key]: !form[key] })}
                      className={cn(
                        "relative h-5 w-9 shrink-0 rounded-full transition-colors",
                        form[key] ? "bg-vb-accent" : "bg-vb-border-strong",
                      )}
                    >
                      <span
                        className={cn(
                          "absolute top-0.5 size-4 rounded-full bg-white transition-all",
                          form[key] ? "left-[18px]" : "left-0.5",
                        )}
                      />
                    </button>
                    <span>{label}</span>
                  </label>
                ))}

                <label className="flex items-center gap-3 text-[13px] text-vb-text-2">
                  <span>输入条排序（小在前）</span>
                  <input
                    type="number"
                    min={0}
                    max={9999}
                    value={form.sort_order}
                    onChange={(e) =>
                      set_form({ ...form, sort_order: Number(e.target.value) || 0 })
                    }
                    className="h-8 w-20 rounded-vb-sm border border-vb-border bg-vb-bg px-2 text-[13px] text-vb-text outline-none focus:border-vb-border-strong"
                  />
                </label>
              </div>
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={saving}
                onClick={() => set_dialog_open(false)}
                className="h-8 rounded-vb-md border border-vb-border px-3 text-[12.5px] text-vb-text-2 hover:bg-vb-surface-hover disabled:opacity-50"
              >
                取消
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => void handle_save()}
                className="h-8 rounded-vb-md bg-vb-accent px-3 text-[12.5px] font-medium text-[var(--accent-contrast,#0d0d0d)] hover:opacity-90 disabled:opacity-50"
              >
                {saving ? "保存中…" : mode === "edit" ? "保存" : "添加"}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      <FeedbackHost />
    </div>
  );
}

/**
 * 任务失败提示适配器：beUI Alert（友好摘要）+ Collapsible（原始详情）。
 *
 * Vue 侧只传真实字段（TaskDetail.error_message / 失败步骤 / result_summary），
 * 这里负责把技术错误归类成用户能看懂的一句话，原始信息始终保留在折叠区。
 */
import {
  Alert,
  AlertAction,
  AlertContent,
  AlertDescription,
  AlertIcon,
  AlertTitle
} from "@beui/components/motion/alert";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleIndicator,
  CollapsibleTrigger
} from "@beui/components/motion/collapsible";
import BeUISurface from "../BeUISurface";

export interface FailedStepInfo {
  step_order: number;
  tool: string;
  description: string;
  output?: string;
}

export interface TaskFailureNoticeProps {
  error: string;
  failedStep?: FailedStepInfo | null;
  resultSummary?: string | null;
  onRetry?: () => void;
}

export interface FailureSummary {
  title: string;
  hint: string;
}

/** 把后端原始错误归类成「用户能做什么」；匹配不到时给统一兜底，不回显原文当标题 */
export function describe_task_failure(raw: string, failed_step?: FailedStepInfo | null): FailureSummary {
  const text = `${raw} ${failed_step?.output ?? ""} ${failed_step?.description ?? ""}`.toLowerCase();
  const hit = (keywords: string[]): boolean => keywords.some((k) => text.includes(k));

  if (hit(["timeout", "timed out", "超时", "etimedout"])) {
    return { title: "执行超时", hint: "任务在限定时间内没有完成，可展开详情查看卡在哪一步，然后重试。" };
  }
  if (hit(["econnrefused", "econnreset", "network", "网络", "连接失败", "fetch failed"])) {
    return { title: "网络连接中断", hint: "请检查网络或后端服务是否可达，恢复后重试。" };
  }
  if (hit(["budget", "token", "额度", "预算"])) {
    return { title: "任务超出预算", hint: "本次执行的 token 预算已用尽，调整预算后重试。" };
  }
  if (hit(["permission", "permission denied", "forbidden", "denied", "权限", "拒绝", "越权"])) {
    return { title: "操作权限不足", hint: "工具或工作区权限被拒绝，检查权限设置后重试。" };
  }
  if (hit(["api key", "apikey", "model", "llm", "模型", "鉴权"])) {
    return { title: "模型调用失败", hint: "请检查模型配置、密钥和可用额度，修复后重试。" };
  }
  if (hit(["tool", "工具", "shell", "command", "code_exec"])) {
    return { title: "工具执行失败", hint: "某个工具没有成功执行，展开详情可查看步骤与原始错误。" };
  }
  if (hit(["cancel", "取消", "abort"])) {
    return { title: "任务已取消", hint: "本次执行被取消，可展开详情确认是否还有未完成步骤。" };
  }
  return { title: "任务执行失败", hint: "可展开下方详情查看原始错误与失败步骤。" };
}

export default function TaskFailureNotice({
  error,
  failedStep = null,
  resultSummary = "",
  onRetry
}: TaskFailureNoticeProps) {
  const summary = describe_task_failure(error, failedStep);
  const raw = error || failedStep?.output || failedStep?.description || "";
  const has_details = Boolean(raw || failedStep || resultSummary);

  return (
    <BeUISurface className="h-auto w-full">
      <div data-task-failure>
        <Alert variant="destructive" defaultOpen>
          <AlertIcon />
          <AlertContent>
            <AlertTitle data-failure-summary>{summary.title}</AlertTitle>
            <AlertDescription>{summary.hint}</AlertDescription>

            {onRetry ? (
              <AlertAction>
                <button
                  type="button"
                  onClick={onRetry}
                  className="rounded-full border border-current/30 px-3 py-1 text-xs font-medium transition-opacity hover:opacity-80"
                >
                  重试
                </button>
              </AlertAction>
            ) : null}

            {has_details ? (
              <Collapsible className="mt-2" data-failure-details>
                <CollapsibleTrigger className="min-h-9 rounded-lg border border-current/20 px-2.5 py-1 text-xs font-medium text-foreground/80 hover:bg-foreground/5">
                  <span>查看详细信息</span>
                  <CollapsibleIndicator />
                </CollapsibleTrigger>
                <CollapsibleContent>
                  <div className="mt-2 flex flex-col gap-2 text-xs">
                    {raw ? (
                      <div>
                        <p className="mb-1 font-medium text-muted-foreground">原始错误</p>
                        <pre
                          data-failure-raw
                          className="m-0 max-h-[220px] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border/60 bg-background/60 p-2 font-mono text-[11px] leading-relaxed text-foreground/85"
                        >
                          {raw}
                        </pre>
                      </div>
                    ) : null}

                    {failedStep ? (
                      <div data-failure-step>
                        <p className="mb-1 font-medium text-muted-foreground">失败步骤</p>
                        <p className="m-0 leading-relaxed text-foreground/85">
                          步骤 {failedStep.step_order} · {failedStep.tool || "工具"}：
                          {failedStep.output || failedStep.description}
                        </p>
                      </div>
                    ) : null}

                    {resultSummary ? (
                      <div>
                        <p className="mb-1 font-medium text-muted-foreground">执行结果</p>
                        <p className="m-0 whitespace-pre-wrap break-words leading-relaxed text-foreground/85">
                          {resultSummary}
                        </p>
                      </div>
                    ) : null}
                  </div>
                </CollapsibleContent>
              </Collapsible>
            ) : null}
          </AlertContent>
        </Alert>
      </div>
    </BeUISurface>
  );
}

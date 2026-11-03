# W3-B-FE 报告（P3 收尾 Wave 3 · B 卡 · 纯前端）

- 角色：AG-FE-EXP2
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 范围：只允许 `frontend/**` 的 5 个可写文件；禁止 backend-java / ai-python / contracts / router / AppLayout / package.json / database
- 验证方式：只跑 `npm run type-check`，**未执行 `npm run build`**（遵守红线）
- 依赖说明：本卡实现时后端 A 卡的 `GET /api/v1/outputs/{output_id}/download` 尚在工作树中未落地，本卡按约定路径先行实现。**事后更新**：A 卡代码已并入 `master` 工作树，契约 `contracts/openapi/java-api.yaml` 的 `L1928` 已含该路径（200 为 `application/octet-stream` 二进制 + 三个响应头，400/404 为 JSON），后端接口已由主 Agent 真机验证通过（见 §4.3）。

---

## 1. 改动文件清单

| # | 文件 | 类型 | 说明 |
|---|---|---|---|
| 1 | `frontend/src/api/request.ts` | 修改 | 新增 `RequestOptions.responseType`；Blob 错误体解析 |
| 2 | `frontend/src/api/resource.ts` | 修改 | 新增 `downloadOutput(output_id): Promise<Blob>` |
| 3 | `frontend/src/views/Outputs.vue` | 修改 | `handle_download` 统一走二进制下载 |
| 4 | `frontend/src/views/Profile.vue` | 修改 | API Key 卡片「编辑」按钮 + 弹窗 create/edit 两态 |
| 5 | `frontend/src/api/auth.ts` | 未改动 | `ApiKeyUpdateRequest` 与 `updateApiKey` 已满足需求，无需改造 |

未新增依赖，未改 `package.json`。

---

## 2. 任务 1：Outputs 统一二进制下载

### 2.1 `request.ts` — `RequestOptions` 增加 `responseType`

```ts
export interface RequestOptions {
  /** true 时不弹出 ElMessage 错误提示（用于校验类探测请求，如 check-phone） */
  silent?: boolean
  /**
   * 响应体解析方式，默认 `json`（按统一响应体 { code, message, data } 拆包）。
   *
   * `blob` 用于文件下载：成功时原样返回二进制，不做 { code, message, data } 拆包；
   * 失败时后端仍可能返回 JSON 错误体（被打包成 Blob），由统一错误分支解析。
   */
  responseType?: 'json' | 'blob'
}
```

### 2.2 `request.ts` — Blob 错误体解析（核心）

`responseType: 'blob'` 时 Axios 会把后端 JSON 错误体一起包装成 `Blob`，直接读 `error.response.data.message` 得到 `undefined`，UI 会显示 `[object Blob]`。因此新增两个 helper：

```ts
/**
 * 把 Blob 响应体还原成可读错误：后端下载接口出错时返回的是 JSON（responseType=blob 后被包装成 Blob），
 * 直接透传会显示成 `[object Blob]`，因此这里先读出文本再解析。
 */
async function readBlobError(payload: Blob, fallbackStatus: number, fallbackMessage: string) {
  try {
    const parsed = JSON.parse(await payload.text()) as { code?: number; message?: string }
    return {
      code: parsed.code ?? fallbackStatus,
      message: parsed.message || fallbackMessage
    }
  } catch {
    return { code: fallbackStatus, message: fallbackMessage }
  }
}

/** 统一错误信息提取：兼容 JSON 统一响应体、Blob 二进制响应体与网络异常 */
async function resolveError(
  error: unknown
): Promise<{ code: number; message: string }> {
  const axiosError = error as AxiosError<ApiResponse | Blob>
  const payload = axiosError.response?.data
  const status = axiosError.response?.status ?? -1

  if (payload instanceof Blob) {
    const fallbackMessage =
      status > 0 ? `下载失败（HTTP ${status}），请稍后重试` : axiosError.message || '网络异常，请稍后重试'
    return readBlobError(payload, status, fallbackMessage)
  }

  const body = payload as ApiResponse | undefined
  return {
    code: body?.code ?? status,
    message: body?.message || axiosError.message || '网络异常，请稍后重试'
  }
}
```

兜底策略：`JSON.parse` 失败（HTML 错误页 / 空体 / 非 JSON）→ 用 HTTP 状态生成 `下载失败（HTTP {status}），请稍后重试`；无响应（网络层失败）→ `网络异常，请稍后重试`。

### 2.3 `request.ts` — `request()` 主体双分支

```ts
export async function request<T>(
  config: AxiosRequestConfig,
  options: RequestOptions = {}
): Promise<T> {
  const response_type = options.responseType ?? 'json'
  let response
  try {
    response = await service.request<ApiResponse<T>>({ ...config, responseType: response_type })
  } catch (error) {
    const { code, message } = await resolveError(error)
    if (!options.silent) {
      ElMessage.error(message)
    }
    throw new ApiError(code, message)
  }

  if (response_type === 'blob') {
    return response.data as unknown as T
  }

  const body = response.data
  if (body.code !== ErrorCode.SUCCESS) {
    if (body.code === ErrorCode.UNAUTHORIZED) {
      handleUnauthorized()
    }
    if (!options.silent) {
      ElMessage.error(body.message || '请求失败')
    }
    throw new ApiError(body.code, body.message)
  }
  // data 允许为 null（如注销账号），此处按 T 返回，调用方自行判空
  return body.data as T
}
```

要点：
- blob 成功分支**在拆包判断之前**返回，绝不把二进制当 JSON 解析。
- 响应拦截器的成功分支 `body.code === 40101` 对 Blob 取到 `undefined`，不影响流程（继续返回 response）；`retryAfterRefresh` 重放时沿用原 `responseType`，blob 请求同样可续期。
- 错误分支统一 `await resolveError(error)`，JSON 与 Blob 共用一条可读错误出口。

### 2.4 `resource.ts` — 新增 `downloadOutput`

```ts
/**
 * 下载产出文件原始二进制（GET /api/v1/outputs/{output_id}/download）。
 *
 * <p>返回后端原样字节流，前端按 `row.file_name` 落盘，不依赖响应头的 Content-Disposition（避免 CORS 暴露头问题）。</p>
 * <p>出错时后端返回 JSON 错误体，`request.ts` 已统一还原为可读 message；本方法 silent，由调用方决定提示文案。</p>
 */
export function downloadOutput(output_id: number): Promise<Blob> {
  return http.get<Blob>(`/api/v1/outputs/${output_id}/download`, undefined, {
    silent: true,
    responseType: 'blob'
  })
}
```

`getOutputContent` 保持原样（L101-110），仍供 `OutputPreview.vue` / `OutputDiff.vue` 使用，语义未变。

### 2.5 `Outputs.vue` — `handle_download` 全类型统一

```ts
/**
 * 下载产出：
 * - 所有类型统一走 GET /outputs/{id}/download 拿原始字节流，按 `row.file_name` 落盘；
 * - 文件名不依赖响应头 Content-Disposition（跨域下浏览器不暴露该头）；
 * - 后端未合并该接口或类型无二进制内容时，如实展示可读错误，不生成 0 字节文件。
 */
async function handle_download(row: OutputItem): Promise<void> {
  try {
    const blob = await downloadOutput(row.id)
    if (!blob.size) {
      ElMessage.error('文件内容为空，已取消下载')
      return
    }
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = row.file_name
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  } catch (error) {
    const message = error instanceof ApiError ? error.message : ''
    ElMessage.error(message || '下载失败，请稍后重试')
  }
}
```

- 不再按 `TEXT_TYPES` 分流，txt/md/csv/json/pdf/word/excel/image 一律走二进制下载。
- 文件名取 `row.file_name`，不读 `Content-Disposition`（跨域不暴露该响应头）。
- `blob.size === 0` 时拒绝生成空文件并明确提示（红线段：不伪造下载成功）。
- objectURL 用完立即 `revokeObjectURL`，不泄漏。
- import 已同步去掉 `getOutputContent` 与 `ErrorCode`（`TEXT_TYPES` / `can_diff` 保留，仅用于是否展示「对比」按钮）。

---

## 3. 任务 2：Profile 编辑 API Key 的模型

### 3.1 契约与后端事实核对（只读核验，未改）

- `contracts/openapi/java-api.yaml` `ApiKeyUpdateRequest`（L4373）：仅 `alias` / `model_name` / `base_url`(nullable) / `is_active`，并明确「不支持更新 api_key」→ 与本卡「编辑态不提交 api_key」完全一致。
- `backend-java/.../ApiKeyServiceImpl.update()`：逐字段判 null 后 `trim()` 再更新，未传字段不动 → 前端只发三字段是安全的最小写。
- `frontend/src/api/auth.ts`：`ApiKeyUpdateRequest`（L193-198）与 `updateApiKey(id, payload)`（L348-350）已存在，**本卡未改该文件**。

### 3.2 新增状态

```ts
/** 弹窗状态：create = 新增；edit = 编辑（只改别名 / 默认模型名 / Base URL） */
const key_mode = ref<'create' | 'edit'>('create')
const editing_key_id = ref<number | null>(null)
const key_saving = ref(false)
```

### 3.3 弹窗逻辑：`handle_create_key` 拆为 create/edit 共用链

```ts
function reset_key_form(): void {
  key_form.provider = 'bailian'
  key_form.alias = ''
  key_form.api_key = ''
  key_form.model_name = ''
  key_form.base_url = ''
}

function open_key_dialog(): void {
  key_mode.value = 'create'
  editing_key_id.value = null
  reset_key_form()
  key_dialog.value = true
}

/** 编辑态：预填可改字段；Provider 与明文 Key 不展示，也不提交 */
function open_edit_key_dialog(row: ApiKey): void {
  key_mode.value = 'edit'
  editing_key_id.value = row.id
  reset_key_form()
  key_form.provider = row.provider || 'bailian'
  key_form.alias = row.alias ?? ''
  key_form.model_name = row.model_name ?? ''
  key_form.base_url = row.base_url ?? ''
  key_dialog.value = true
}

/** 校验并归一化可编辑字段（trim；别名/模型名 ≤50，Base URL ≤200） */
function normalize_key_fields(): { alias: string; model_name: string; base_url: string } | null {
  const alias = key_form.alias.trim()
  const model_name = key_form.model_name.trim()
  const base_url = (key_form.base_url ?? '').trim()
  if (!alias || !model_name) {
    ElMessage.warning('别名与模型名为必填项')
    return null
  }
  if (alias.length > 50 || model_name.length > 50) {
    ElMessage.warning('别名与模型名不能超过 50 个字符')
    return null
  }
  if (base_url.length > 200) {
    ElMessage.warning('Base URL 不能超过 200 个字符')
    return null
  }
  return { alias, model_name, base_url }
}

async function handle_save_key(): Promise<void> {
  const fields = normalize_key_fields()
  if (!fields) return

  const api_key = key_form.api_key.trim()
  if (key_mode.value === 'create' && !api_key) {
    ElMessage.warning('请填写 API Key')
    return
  }
  if (key_mode.value === 'edit' && editing_key_id.value == null) return

  key_saving.value = true
  try {
    if (key_mode.value === 'edit') {
      await updateApiKey(editing_key_id.value as number, {
        alias: fields.alias,
        model_name: fields.model_name,
        base_url: fields.base_url
      })
      ElMessage.success('已保存')
    } else {
      await createApiKey({
        provider: key_form.provider,
        alias: fields.alias,
        api_key,
        model_name: fields.model_name,
        base_url: fields.base_url
      })
      ElMessage.success('已添加')
    }
    key_dialog.value = false
    await load_api_keys()
  } catch {
    // request.ts 已弹出可读错误；弹窗保留，用户修正后可直接重试
  } finally {
    key_saving.value = false
  }
}
```

- 编辑态调用点用**字面量对象**构造请求体，不 spread `key_form`，因此 `api_key` / `provider` / `is_active` 不可能被带入。
- `api_key` 仅在 `key_mode === 'create'` 分支使用。
- 成功才关闭弹窗并 `load_api_keys()` 刷新列表；失败 `catch` 不关闭弹窗、不吞错误（全局 toast 显示后端可读 message）。

### 3.4 模板：卡片「编辑」按钮 + 弹窗两态化

卡片按钮（位于「停用/启用」之前）：

```html
<button
  v-ripple
  type="button"
  class="pf-btn pf-btn--small"
  @click="open_edit_key_dialog(row as ApiKey)"
>
  编辑
</button>
```

弹窗：

```html
<el-dialog
  v-model="key_dialog"
  :title="key_mode === 'edit' ? '编辑 API Key' : '添加 API Key'"
  width="480px"
>
  <el-form label-position="top">
    <el-form-item v-if="key_mode === 'create'" label="提供商"> … </el-form-item>
    <el-form-item label="别名">
      <el-input v-model="key_form.alias" maxlength="50" show-word-limit />
    </el-form-item>
    <el-form-item v-if="key_mode === 'create'" label="API Key（明文仅本次提交使用）">
      <el-input v-model="key_form.api_key" type="password" show-password />
    </el-form-item>
    <el-form-item label="默认模型名">
      <el-input v-model="key_form.model_name" maxlength="50" show-word-limit placeholder="如 qwen3.8-flash" />
    </el-form-item>
    <el-form-item label="自定义 Base URL（可选）">
      <el-input v-model="key_form.base_url" maxlength="200" show-word-limit />
    </el-form-item>
  </el-form>
  <p class="pf-note">
    这里填的是该 API Key 的默认模型名；已单独配置 model_name 的 Agent 不受影响。
  </p>
  <template #footer>
    <el-button @click="key_dialog = false">取消</el-button>
    <el-button type="primary" :loading="key_saving" @click="handle_save_key">
      {{ key_mode === 'edit' ? '保存' : '添加' }}
    </el-button>
  </template>
</el-dialog>
```

- 编辑态隐藏「提供商」与「API Key 明文」两个 `el-form-item`。
- 三处长度上限：`alias` 50、`model_name` 50、`base_url` 200（`maxlength` + `normalize_key_fields` 双重把关）。
- 提示文案明确区分「API Key 默认模型名」与「Agent 级 model_name」。
- Profile 其它分区（账号、偏好、播报、安全）与「停用/启用」「删除」逻辑均未改动。

---

## 4. 验收

### 4.1 `npm run type-check`（原始输出）

```
cd frontend
npm run type-check
```

```
npm notice run verbot-frontend@0.1.0 type-check
npm notice run vue-tsc --noEmit
EXITCODE=0
```

无任何 TS 诊断，基线 0 error 未回退。**未执行 `npm run build`。**

### 4.2 静态检查项

**(a) 编辑态请求体不含 `api_key`** — `Profile.vue` L227-232：

```ts
if (key_mode.value === 'edit') {
  await updateApiKey(editing_key_id.value as number, {
    alias: fields.alias,
    model_name: fields.model_name,
    base_url: fields.base_url
  })
```

仅三字段；`api_key` 只出现在 L235-241 的 create 分支。

**(b) Outputs 下载不再调用 `getOutputContent`** — 全仓 grep `getOutputContent|downloadOutput`：

```
frontend/src/api/resource.ts:101:  export function getOutputContent(          ← 定义保留（预览/对比用）
frontend/src/api/resource.ts:118:  export function downloadOutput(           ← 新增定义
frontend/src/views/Outputs.vue:11:  import { deleteOutput, downloadOutput, ... }
frontend/src/views/Outputs.vue:123: const blob = await downloadOutput(row.id)
frontend/src/components/OutputDiff.vue:17:  import { getOutputContent, ... }
frontend/src/components/OutputDiff.vue:102-103: getOutputContent(...)      ← 对比，语义未改
frontend/src/components/OutputPreview.vue:11: import { getOutputContent, ... }
frontend/src/components/OutputPreview.vue:44: const data = await getOutputContent(...)  ← 预览，语义未改
```

`Outputs.vue` 中 `getOutputContent` 零命中，预览/对比组件仍走 content 接口且未改动。

### 4.3 接口真机验证（A 卡合并后由主 Agent 执行）

本卡交付时后端接口尚未落地，E2E 留待合并后执行。A 卡并入工作树后，主 Agent 用 `demo / VerbotDemo2026!` 实跑结果如下。

**后端单测**（`mvn -B '-Dtest=OutputControllerDownloadTest,OutputServiceImplDownloadTest' test`）：

```
Tests run: 8, Failures: 0, Errors: 0, Skipped: 0
BUILD SUCCESS
EXITCODE=0
```

**接口实测**（Java 8082，前端调用路径 `/api/v1/outputs/{id}/download` 与后端路由完全一致）：

| 用例 | 数据 | 结果 |
|---|---|---|
| 文本下载 | id=9 `NOTE.txt` | 200 `text/plain` 53B，SHA256 与源文件一致 |
| docx 二进制 | id=5 中文长文件名（登记大小 204800，磁盘实际 604） | 200 `application/vnd.openxmlformats-officedocument.wordprocessingml.document` 604B（以磁盘实际大小为准），SHA256 一致 |
| pdf 二进制 | id=10 `verify-report.pdf` | 200 `application/pdf` 604B，SHA256 一致 |
| 磁盘文件缺失 | id=5 造文件前 | 404 `{"code":40401,"message":"产出文件已不在磁盘上：C:/tmp/长文件名.docx"}` |
| 记录不存在 | id=999999 | 404 `{"code":40401,"message":"产出文件不存在"}` |
| 软删记录 | id=6（`is_deleted=1`） | 404 `{"code":40401,"message":"产出文件不存在"}` |
| 未登录 | 无 Authorization | 401 `{"code":40101,"message":"未登录或 Token 失效"}` |

错误分支一律 `Content-Type: application/json`，前端 `readBlobError()` 的 Blob → text → JSON.parse → message 链路因此可用，不会出现 `[object Blob]`。

docx 响应头（RFC 5987 双写，`filename*` 解码后与 DB `file_name` 完全一致）：

```
Content-Disposition: attachment; filename="____________________________________________.docx"; filename*=UTF-8''%E8%BF%99%E6%98%AF%E4%B8%80%E4%B8%AA%E9%9D%9E%E5%B8%B8%E9%95%BF%E7%9A%84%E4%B8%AD%E6%96%87%E9%A1%B9%E7%9B%AE%E6%80%BB%E7%BB%93%E6%8A%A5%E5%91%8A%E6%96%87%E4%BB%B6%E5%90%8D%E7%94%A8%E4%BA%8E%E9%AA%8C%E8%AF%81%E5%90%8E%E7%BC%80%E4%BF%9D%E7%9C%9F%E8%BF%99%E8%A1%8C%E6%96%87%E6%9C%AC%E8%B6%B3%E5%A4%9F%E9%95%BF%E4%BC%9A%E8%A7%A6%E5%8F%91%E7%9C%81%E7%95%A5%E5%8F%B7%E6%88%AA%E6%96%AD%E6%9C%BA%E5%88%B6.docx
X-Content-Type-Options: nosniff
Cache-Control: private, no-store
Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document
Content-Length: 604
```

前端不依赖该头（按 `row.file_name` 落盘），故跨域未暴露响应头也不影响下载文件名；上面的验证只证明后端头符合契约。

**预览链路无回归**：`GET /outputs/9/content` 仍返回 200 JSON（`source: snapshot`）；`GET /outputs/10/content` 对 pdf 仍返回 400 `40001 该文件类型不支持文本预览：pdf`，与下载通道互不影响。

**浏览器 UI 已确认（2026-10-31，主机 Chrome + CDP，经 5175 同源代理）**：

- Outputs 页面实际点击“下载”：`NOTE.txt` 落盘 53B、`verify-report.pdf` 落盘 604B，文件名与列表一致，无 0 字节文件；
- Profile 点击“编辑”：弹窗标题为“编辑 API Key”，Provider / API Key 明文输入均不展示；模型改为 `qwen-plus-p3test` 后页面标签立即更新，`GET /api_keys` 读到新值（已持久化），验收后恢复 `qwen-plus`；
- 两页控制台 error = 0。

---

## 5. 红线自检

| 红线 | 结论 |
|---|---|
| 不伪造下载成功 | 通过：`blob.size === 0` 直接报错取消；后端异常如实透出 message |
| 不把 Blob 当 JSON | 通过：blob 分支在 `body.code` 判断之前返回；仅在错误体上 `text() + JSON.parse` 且带 try/catch |
| 不改 Profile 其它设置 | 通过：仅动 API Key 卡片与弹窗，其它分区零改动 |
| 不引入新依赖 | 通过：未改 `package.json`，未新增 import 包 |
| 不改后端 / 契约 / 路由 / 布局 | 通过：改动仅限 4 个前端文件（auth.ts 未改） |
| 只跑 type-check，禁止 build | 通过：仅执行 `npm run type-check` |

---

## 6. 遗留 / 依赖项

1. **后端 A 卡已并入（原依赖已解除）**：`/api/v1/outputs/{output_id}/download` 已在契约 `L1928` 与后端实现中落地，路径与响应语义与本卡 `downloadOutput` 完全一致（二进制流 + JSON 错误体）；§4.3 的 API 与浏览器 UI 点击均已验证。
2. **`getOutputContent` 仍用于预览/对比**：其 40001「类型不支持」语义保留给预览场景，与下载链路互不影响。
3. 契约当前 `ApiKeyUpdateRequest` 允许传 `is_active`，本卡编辑保存时刻意不传（停用/启用由独立按钮负责），避免误改状态。
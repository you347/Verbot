# 任务卡 · T34 部分 + T35 · 前端体验与设备授权闭环（AG-FE-EXP）

- 任务编号：P3-W1-C（对应 `P3落地设计.md` T34 / T35）
- 角色：**AG-FE-EXP**（只做前端）
- 仓库根：`c:\Users\Lenovo\Desktop\Verbot`
- 本卡可写路径：
  - `frontend/src/api/request.ts`、`api/auth.ts`、`api/resource.ts`
  - `frontend/src/views/Login.vue`、`views/Outputs.vue`、**新增** `views/DeviceAuthorize.vue`
  - `frontend/src/router/index.ts`（**只允许新增一条路由**，不改既有路由/守卫）
- 交付物：`doc/电子规划/p3/report/T34-T35-报告.md`（需要新建目录）

## 一、现状（开工前必须复核）

| 项 | 现状 | 证据 |
| --- | --- | --- |
| Token refresh | **无**：401/40101 直接清 Token 跳登录 | `api/request.ts` 响应拦截；`api/auth.ts` 已有 `refreshToken()` 函数但无人调用 |
| 设备码登录 | **半闭环**：`Login.vue` 有 device 模式、轮询、approved 自动登录；**没有网页端确认授权页**（`/auth/device/info`、`/auth/device/approve` 前端无调用） | `Login.vue` device 分支；`api/auth.ts` 只有 `requestDeviceCode` / `pollDeviceToken` |
| Outputs 下载 | **无**：点击「下载」只弹「待后端确认」 | `views/Outputs.vue#handle_download` |
| Profile 改模型 | **不做**（Java `UserSettings` 无 model 字段） | 本卡范围外，见 §四 |

## 二、输入（真源）

1. `contracts/openapi/java-api.yaml`：
   - `POST /api/v1/auth/refresh`（刷新 Token）
   - `POST /api/v1/auth/device/code`、`GET /api/v1/auth/device/info`、`POST /api/v1/auth/device/approve`、
     `POST /api/v1/auth/device/token`
   - `GET /api/v1/outputs/{output_id}/content`（**仅文本类**，二进制返回 40001）
2. `doc/电子规划/p3/P3落地设计.md` §五 体验补全表、T34 / T35。
3. `contracts/**` **只读**；本卡不改契约。

## 三、动作

### C1. Token 静默续期（T34）

1. `api/request.ts` 响应拦截：命中 HTTP 401 或业务码 40101 时：
   - 只尝试一次 refresh；**单飞**（并发 401 共用同一个 refresh Promise，不并发刷新）；
   - refresh 成功 → 用新 Token 重放原请求（最多重放一次），不跳登录页；
   - refresh 失败 → 清 Token + 跳登录（保留 redirect），**只跳一次**，不得循环。
2. 以下路径**不触发** refresh（避免递归/误伤）：`/auth/login`、`/auth/refresh`、`/auth/send-code`、
   `/auth/register`、`/auth/password`、`/auth/reset-password`、`/auth/device/*`。
3. refresh 请求必须走「不走拦截器」的通道（独立 axios 实例或内部标记），否则会递归。
4. 新 Token 写回 `localStorage`（`setToken`），并更新请求头默认值；不新增全局状态库。

### C2. 设备授权确认页（T35）

1. 新增 `views/DeviceAuthorize.vue`，路由 `/device/authorize`（挂在 AppLayout 下，需登录；
   未登录由既有守卫带 `redirect` 去登录，登录后回到本页）。
2. 页面读取 query `user_code`：
   - 调 `GET /api/v1/auth/device/info?user_code=…` 展示 `client_name`、`status`、剩余有效期；
   - `pending` → 显示「确认授权 / 拒绝」两个动作；
   - `approved` → 显示「已授权，可回到设备页」；
   - `denied` / `expired` → 分别显示可读原因，不显示确认按钮。
3. 「确认授权」→ `POST /api/v1/auth/device/approve`（带当前登录 Token）→ 成功后刷新状态为 approved；
   失败按后端错误码展示（404 = 授权码不存在或已过期），**不伪造成功**。
4. `api/auth.ts` 补：`getDeviceInfo(user_code)`、`approveDevice(user_code)` 及类型（字段以契约为准）。
5. `Login.vue` 的 device 模式：把 `verification_uri_complete` 作为「在本机浏览器确认授权」的入口
   （新标签打开该地址）；轮询逻辑保持现状，不重写。

### C3. Outputs 文本下载（T34 部分）

1. `api/resource.ts` 补 `getOutputContent(output_id)`，对应 `GET /api/v1/outputs/{output_id}/content`。
2. `views/Outputs.vue#handle_download`：
   - 文本类（txt / md / csv / json）→ 取 content，构造 `Blob`，以 `file_name` 触发下载；
   - 二进制类（pdf / word / excel / image）→ 明确提示「该类型暂不支持下载（后端尚无二进制通道）」；
   - 40001/404 → 展示可读错误，不下载空文件、不伪造成功。
3. **不做**「原文件/快照」的二进制下载——那需要 Java 新增流式端点，列为 Wave 2 的 Java 尾巴。

## 四、禁止

- 不改 `styles/**`、`theme.css`、`AppLayout.vue`、`components/shell/**`、`components/workbench/**`、
  `views/{Tasks,Dashboard}.vue`（01/02 的领地）。
- 不改 `package.json`；**只跑 `npm run type-check`，禁止 `npm run build`**（另两路可能同时构建）。
- 不改 `contracts/**`、`backend-java/**`、`ai-python/**`。
- 不伪造 refresh 成功、不伪造下载成功、不在设备授权失败时显示成功态。
- Profile 改模型**不在本卡**：Java `UserSettings` 没有 model 字段，需先补 L1/Java，本卡只上报。

## 五、验收（缺一不可，贴原始输出）

```powershell
cd frontend
npm run type-check
```

- `type-check` EXITCODE=0，0 error。
- **Token refresh 正/负例**：
  1. 登录后调用一次 `refreshToken()`（或触发一次 401），新 Token 写入 localStorage，
     随后受保护请求成功，页面**没有闪回登录页**；
  2. 手动把 localStorage 的 Token 改成非法值 → 触发一次 refresh 失败 → 清 Token 并跳登录，
     控制台/网络面板只能看到**一次** refresh 请求（无循环）。
- **设备授权闭环**（两个浏览器上下文）：
  1. 设备页（`/login?mode=device` 或既有入口）生成 `user_code` 与 `verification_uri_complete`；
  2. 打开确认页 `/device/authorize?user_code=…`，登录 demo → 看到 client_name/状态 → 确认授权；
  3. 设备页轮询变为 `approved` 并拿到 Token 自动登录；拒绝/过期路径分别验证提示。
- **Outputs**：
  1. 文本类产出点「下载」能落盘，文件名正确；
  2. 二进制类产出显示「暂不支持下载」，不产生 0 字节文件。
- 贴：`type-check` 尾部、刷新前后的 token 长度对比（不打印 token 明文）、6 个接口的实际状态码、
  Outputs 下载的浏览器下载记录。

## 六、依赖与风险

| 项 | 说明 |
| --- | --- |
| 依赖 | 后端 `/auth/refresh`、`/auth/device/*`、`/outputs/{id}/content` 均已实现（无需等 A/B 卡） |
| 风险 | refresh 与并发请求竞态 → 单飞 Promise + 等待队列；重放必须带新 Token |
| 风险 | 设备确认页在 AppLayout 下会显示侧栏 → 只新增路由，不改布局；若视觉上不合适，用既有页面容器，不碰 `AppLayout` |
| 风险 | `/outputs/{id}/content` 只支持文本类 → 必须如实区分，不能把二进制当文本下载 |

# 桌面端代码签名与自动更新

> 范围：Tauri v2 桌面壳（`desktop/`）的 Windows 安装包代码签名、Tauri updater 签名与更新清单发布流程。
> 原则：证书、私钥、更新源地址只经环境变量或 CI secrets 注入；仓库内不保存、不打印任何密钥。

## 1. 组件与配置

| 位置 | 作用 |
|---|---|
| `desktop/src-tauri/Cargo.toml` / `src/lib.rs` | 注册 `tauri-plugin-updater` 与 `tauri-plugin-process` |
| `desktop/src-tauri/capabilities/default.json` | 声明 `updater:default`、`process:default` 权限 |
| `desktop/src-tauri/tauri.conf.json` | 基础配置 `bundle.createUpdaterArtifacts=false`（本地开发构建无需私钥）；不写死公钥与更新源 |
| `frontend/src/api/updater.ts` | 前端检查更新 / 下载安装后重启；非 Tauri 环境返回 no-op |
| `frontend/src/main.ts` | Tauri 启动后静默检查一次更新；发现新版本弹出提示，用户点击后下载安装并重启 |
| `scripts/desktop-release.ps1` | 发布构建入口：校验凭据 → 注入临时 Tauri 配置 → 构建 → 校验 Authenticode → 生成 `latest.json` |
| `.github/workflows/desktop-release.yml` | 推送 `v*` 标签或手动触发的 Windows 签名发布流水线 |

## 2. 一次性准备

### 2.1 Tauri updater 密钥对

```powershell
# 在受控机器上生成（私钥务必离线保存/放入 CI secrets，不入库）
cd desktop
npm run tauri signer generate -- -w "$env:USERPROFILE\.tauri\verbot-updater.key"
```

- 公钥（`*.key.pub` 内容）→ `TAURI_UPDATER_PUBKEY`
- 私钥文件内容或路径 → `TAURI_SIGNING_PRIVATE_KEY`
- 私钥口令（如有）→ `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`

### 2.2 Windows 代码签名证书

- 将代码签名证书（EV/OV Code Signing）导入构建机的 `Cert:\CurrentUser\My` 或 `Cert:\LocalMachine\My`；
- 证书指纹（40 位十六进制，无空格）→ `VERBOT_WIN_CERT_THUMBPRINT`；
- CI 可选：`VERBOT_WIN_CERT_PFX_BASE64` + `VERBOT_WIN_CERT_PFX_PASSWORD`，流水线会先 `Import-PfxCertificate` 到当前用户存储；
- 时间戳服务默认 `http://timestamp.digicert.com`，可用 `VERBOT_WIN_TIMESTAMP_URL` 覆盖。

### 2.3 更新源

需要一个 HTTPS 静态文件服务承载：

```text
https://<updates-host>/<prefix>/latest.json
https://<updates-host>/<prefix>/releases/Verbot_<version>_x64-setup.exe
https://<updates-host>/<prefix>/releases/Verbot_<version>_x64-setup.exe.sig
```

- `latest.json` 地址 → `TAURI_UPDATER_ENDPOINT`（必须 https）；
- 安装包下载根地址 → `TAURI_UPDATER_DOWNLOAD_BASE`（同样要求 https，脚本会校验）。

## 3. 发布步骤

```powershell
# 设置环境变量（或由 CI secrets 注入）后执行
.\scripts\desktop-release.ps1 -Notes "本次更新说明"

# 本地验证脚本逻辑但暂不做 Authenticode 校验（仅内部测试，产物不可分发）
.\scripts\desktop-release.ps1 -SkipCodeSign -SkipFrontendBuild
```

脚本行为（fail-closed）：

1. 缺少 `TAURI_UPDATER_PUBKEY` / `TAURI_SIGNING_PRIVATE_KEY` / `TAURI_UPDATER_ENDPOINT` / `TAURI_UPDATER_DOWNLOAD_BASE` / `VERBOT_WIN_CERT_THUMBPRINT` 任一凭据即失败退出；
2. 通过 `--config` 临时合并 Tauri 配置（`bundle.createUpdaterArtifacts=true`、`bundle.windows.certificateThumbprint/digestAlgorithm/timestampUrl`、`plugins.updater.pubkey/endpoints`），临时配置在构建后删除；
3. 校验安装包 `Get-AuthenticodeSignature` 必须为 `Valid`；
4. 复制安装包与 `.exe.sig` 到 `dist-release/desktop/`，生成 `latest.json`（`platforms.windows-x86_64.signature/url`）；
5. 将 `latest.json` 上传到 `TAURI_UPDATER_ENDPOINT`，安装包与 `.sig` 上传到 `TAURI_UPDATER_DOWNLOAD_BASE`。

## 4. 客户端行为

- 安装版启动后静默调用 updater `check()`；更新源未配置（本地开发构建）或网络失败时静默忽略；
- 发现新版本：提示“发现新版本 x.y.z”，用户点击“下载并安装”后由 Tauri updater 校验 `.sig`（基于公钥）并安装，随后 `relaunch()` 重启；
- 若签名校验失败，Tauri updater 拒绝安装（不会执行未签名更新包）。

## 5. 已知边界

- 本仓库未包含真实证书与更新服务器；首次真实发布前需按第 2 节准备并注入 secrets；
- 便携版 NSIS 安装器（`desktop/installer/verbot-desktop.nsi`，打整包便携环境）与 Tauri NSIS 安装包是两条分发链路：便携安装器需用同一证书另行 `signtool sign`（可在发布脚本外接入）；
- GitHub Actions 本地未实际执行，首次推送 `v*` 标签后需观察一次流水线运行结果（workflow 已按下方清单修正 secrets 条件与权限）。

## 6. 首次真实发布与「旧版本 → 新版本」自动更新验证清单

> 以下步骤需要真实的 Windows 代码签名证书、Tauri updater 密钥对与 HTTPS 更新源；本地无这些凭据时无法完成，只能验证脚本 fail-closed 与语法。

1. **配置 secrets**（仓库 Settings → Secrets and variables → Actions）：
   `TAURI_UPDATER_PUBKEY`、`TAURI_SIGNING_PRIVATE_KEY`、`TAURI_SIGNING_PRIVATE_KEY_PASSWORD`（可空）、`TAURI_UPDATER_ENDPOINT`、`TAURI_UPDATER_DOWNLOAD_BASE`、`VERBOT_WIN_CERT_THUMBPRINT`；
   若使用 PFX 而非预装证书，再加 `VERBOT_WIN_CERT_PFX_BASE64`、`VERBOT_WIN_CERT_PFX_PASSWORD`。
2. **本地 fail-closed 冒烟**（无需凭据）：不设置上述环境变量运行 `.\scripts\desktop-release.ps1 -OutDir $env:TEMP\verbot-release-check`，应在凭据校验阶段直接报错退出。
3. **跑一次发布流水线**：推送测试标签（如 `v0.1.1-rc1`）或手动 `workflow_dispatch`，确认：
   - `Validate signing secrets` 通过；
   - PFX 步骤按 `env.HAS_PFX` 正确执行/跳过（不再在 `if` 中直接引用 `secrets`）；
   - `Build signed desktop release` 产出安装包、`.exe.sig` 与 `latest.json`；
   - `Get-AuthenticodeSignature` 为 `Valid`。
4. **上传更新源**：把 `latest.json` 放到 `TAURI_UPDATER_ENDPOINT`，把 `Verbot_<version>_x64-setup.exe` 与 `.sig` 放到 `TAURI_UPDATER_DOWNLOAD_BASE` 下。
5. **端到端验证**：
   - 在干净机器安装旧版本（如 `0.1.0`），确认可正常启动；
   - 启动新版本发布流程后，旧版启动应弹出「发现新版本 x.y.z」；
   - 点击下载并安装，确认验签通过、安装完成、应用自动重启且版本号变为新版本；
   - 负向验证：篡改 `latest.json` 或替换安装包后，updater 应拒绝安装（签名校验失败）。
6. **记录结果**：把流水线 run 链接、签名证书主题、版本号与端到端验证结论补充到发布记录/运维手册。

## 7. 本机自签名端到端演练记录（2026-12-21）

> 目的：在**没有真实 Windows 代码签名证书/公网更新源**的情况下，用自签名证书 + Tauri updater 测试密钥 + 本机 HTTPS 更新源验证整条链路可跑通；不替代真实证书与 GitHub Actions 实跑（发布前仍需按第 6 节执行）。

- **签名证书**：`New-SelfSignedCertificate -Type CodeSigningCert -Subject "CN=Verbot Dev SelfSigned Test"`，临时加入当前用户 `Root`/`TrustedPublisher` 信任（演练后删除）。
- **updater 密钥**：`tauri signer generate` 生成测试密钥对，对 `Verbot_0.1.0` 与 `Verbot_0.1.1` 生成 `.exe.sig` 与 `latest.json`；`TAURI_UPDATER_ENDPOINT=https://localhost:8443/latest.json`，`TAURI_UPDATER_DOWNLOAD_BASE=https://localhost:8443/releases`。
- **HTTPS 更新源**：本机 Python `ThreadingHTTPServer` + 自签 CA 签发的 `localhost/127.0.0.1` 服务器证书（临时信任 CA，演练后删除）。
- **结果**：
  1. `scripts/desktop-release.ps1 -SkipFrontendBuild` 成功产出 0.1.0 旧版与 0.1.1 新版（均含 `Authenticode Status=Valid`，`CN=Verbot Dev SelfSigned Test`；`latest.json` 含 `windows-x86_64` 签名与下载 URL）；
  2. 静默安装 0.1.0 后启动应用，出现「发现新版本 0.1.1」提示；
  3. 点击「下载并安装」后 HTTPS 更新源记录到 `GET /latest.json` → 200 与 `GET /releases/Verbot_0.1.1_x64-setup.exe` → 200；下载的安装包 `Get-AuthenticodeSignature` 为 `Valid`，updater 验签通过；
  4. 应用自动退出并由 NSIS 安装升级，随后自动重启；安装目录 `verbot-desktop.exe` 的 `ProductVersion/FileVersion` 由 `0.1.0` 变为 `0.1.1`，重启后再次请求 `/latest.json` 无更新提示（版本已最新）；
  5. 演练后已卸载测试安装、删除测试证书/CA 与 `.run/selftest-*` 临时密钥/产物。
- **仍未验证（发布前必做）**：真实 CA 代码签名证书（或 EV/OV 证书时间戳）、GitHub Actions `desktop-release.yml` 实际运行、真实公网 HTTPS 更新源与「旧版→新版」跨机器验证、篡改 `latest.json`/安装包的负向拒绝验证。
- **顺带修复**：`desktop-release.ps1` 直接调用 `desktop/node_modules/.bin/tauri.cmd build --config ...`（避免 `npm run tauri build -- --config` 被 npm 当自身配置吞掉），并新增 `Invoke-External` 防止 PowerShell 5 将工具 stderr 误判为终止错误。

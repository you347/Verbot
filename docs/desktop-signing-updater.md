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
- 安装包下载根地址 → `TAURI_UPDATER_DOWNLOAD_BASE`。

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
- GitHub Actions 本地未实际执行，首次推送 `v*` 标签后需观察一次流水线运行结果。

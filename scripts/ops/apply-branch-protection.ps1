<#
.SYNOPSIS
    为 GitHub master/release 分支应用分支保护，并给 v* 标签加保护。

.DESCRIPTION
    分支保护无法由 GitHub Actions YAML 配置，必须用仓库管理员 token 调 API。
    本脚本只做一件事：把既定保护策略提交给 GitHub；不修改代码、不提交、不推送。

    前置：
      - 已安装 GitHub CLI（gh）并完成 `gh auth login`；
      - token 具备 repo 管理权限（经典 PAT 的 repo scope，或 fine-grained 的
        Administration: Read and write）；
      - 远端仓库为 GitHub（origin 是 Gitee 时需显式 -Repo owner/name）。

    默认要求 5 个 check 必过：static / migrations / python / java / frontend。
    -IncludeE2E 追加 e2e-core（建议该 workflow 首次稳定跑绿后再加）。

.EXAMPLE
    $env:GH_TOKEN = '<admin-token>'
    pwsh -NoProfile -File scripts/ops/apply-branch-protection.ps1 -DryRun
    pwsh -NoProfile -File scripts/ops/apply-branch-protection.ps1
#>
[CmdletBinding()]
param(
    [string]$Repo = 'you347/Verbot',
    [string]$Branch = 'master',
    [string[]]$RequiredChecks = @('static', 'migrations', 'python', 'java', 'frontend'),
    [switch]$IncludeE2E,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

if ($IncludeE2E -and ($RequiredChecks -notcontains 'e2e-core')) {
    $RequiredChecks += 'e2e-core'
}

$payload = [ordered]@{
    required_status_checks = [ordered]@{
        strict   = $true
        contexts = @($RequiredChecks)
    }
    enforce_admins = $true
    required_pull_request_reviews = [ordered]@{
        dismiss_stale_reviews           = $true
        require_code_owner_reviews      = $false
        required_approving_review_count = 1
    }
    restrictions                     = $null
    required_linear_history          = $true
    allow_force_pushes               = $false
    allow_deletions                  = $false
    required_conversation_resolution = $true
}

$json = $payload | ConvertTo-Json -Depth 10

Write-Host "repo   = $Repo"
Write-Host "branch = $Branch"
Write-Host "checks = $($RequiredChecks -join ', ')"
Write-Host ""
Write-Host "payload:"
Write-Host $json

if ($DryRun) {
    Write-Host ""
    Write-Host "[DryRun] 未调用 GitHub API"
    exit 0
}

$gh = Get-Command gh -ErrorAction SilentlyContinue
if (-not $gh) {
    throw "未找到 gh（GitHub CLI）。安装后执行 gh auth login，或改用 curl 调 API。"
}

if (-not $env:GH_TOKEN -and -not $env:GITHUB_TOKEN) {
    throw "缺少 GH_TOKEN/GITHUB_TOKEN（需要仓库管理员权限）。"
}

Write-Host ""
Write-Host "应用分支保护..."
$json | gh api --method PUT "repos/$Repo/branches/$Branch/protection" --input - | Out-Host
if ($LASTEXITCODE -ne 0) {
    throw "分支保护设置失败（退出码 $LASTEXITCODE）。确认 token 具备 Administration 写权限。"
}

Write-Host "应用 v* 标签保护..."
$tagPayload = @{ pattern = 'v*' } | ConvertTo-Json
$tagPayload | gh api --method POST "repos/$Repo/tags/protection" --input - | Out-Host
if ($LASTEXITCODE -ne 0) {
    Write-Warning "标签保护设置失败（可能已存在或 token 权限不足）；分支保护已生效。"
}

Write-Host ""
Write-Host "[PASS] 分支保护已应用：$Branch"

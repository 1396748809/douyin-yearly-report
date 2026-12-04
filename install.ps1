# 抖音年度报告 Skill 安装器（Windows）—— 把本仓库装到各 AI 工具的 skills 目录。
# 用法: powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 [目标目录]
#   不传参数时，自动检测并安装到 WorkBuddy / Claude Code / Codex 的 skills 目录。
param(
    [string]$TargetDir = ""
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SkillName = "douyin-yearly-report"

function Install-To([string]$Target) {
    $Dest = Join-Path $Target $SkillName
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
    Copy-Item -Path (Join-Path $ScriptDir '*') -Destination $Dest -Recurse -Force -Exclude '.git','install.sh','install.ps1'
    Write-Host "已安装到: $Dest"
}

function Get-Targets {
    $list = @()
    $wb = Join-Path $HOME '.workbuddy\skills'
    if (Test-Path $wb) { $list += $wb }
    $claude = Join-Path $HOME '.claude\skills'
    if (Test-Path $claude) { $list += $claude }
    $codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
    $codex = Join-Path $codexHome 'skills'
    if (Test-Path $codex) { $list += $codex }
    return $list
}

if ($TargetDir -ne "") {
    Install-To $TargetDir
}
else {
    $targets = Get-Targets
    if ($targets.Count -eq 0) {
        Write-Host "未检测到已知 AI 工具的 skills 目录。请手动指定目标目录。"
        Write-Host "例如 WorkBuddy:   .\install.ps1 -TargetDir $HOME\.workbuddy\skills"
        Write-Host "例如 Claude Code: .\install.ps1 -TargetDir $HOME\.claude\skills"
        Write-Host "例如 Codex:       .\install.ps1 -TargetDir $HOME\.codex\skills"
        exit 1
    }
    foreach ($t in $targets) { Install-To $t }
}

Write-Host ""
Write-Host "安装完成。用法：对 AI 说「生成我的抖音年度报告」即可。"
Write-Host "首次使用会引导安装官方 CLI (douyin-open-cli) 并扫码授权，只读你的浏览/互动记录，本地生成报告。"

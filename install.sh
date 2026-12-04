#!/usr/bin/env bash
# 抖音年度报告 Skill 安装器 —— 把本仓库装到各 AI 工具的 skills 目录。
# 用法: bash install.sh [目标目录]
#   不传参数时，自动检测并安装到 WorkBuddy / Claude Code / Codex 的 skills 目录。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_NAME="douyin-yearly-report"

# 各工具的 skills 目录候选（按优先级）
detect_targets() {
  local t
  # WorkBuddy 用户级 skills
  t="$HOME/.workbuddy/skills";        [ -d "$t" ] && echo "$t"
  # Claude Code
  t="$HOME/.claude/skills";           [ -d "$t" ] && echo "$t"
  # Codex（支持 CODEX_HOME）
  local codex_home="${CODEX_HOME:-$HOME/.codex}"
  t="$codex_home/skills";             [ -d "$t" ] && echo "$t"
}

install_to() {
  local target="$1"
  local dest="$target/$SKILL_NAME"
  mkdir -p "$dest"
  # 拷贝本仓库内容（排除 .git 与自身安装脚本）
  rsync -a --exclude '.git' --exclude 'install.sh' --exclude 'install.ps1' "$SCRIPT_DIR"/ "$dest"/ 2>/dev/null \
    || cp -R "$SCRIPT_DIR/." "$dest/"
  echo "已安装到: $dest"
}

TARGET="${1:-}"

if [ -n "$TARGET" ]; then
  install_to "$TARGET"
else
  found=0
  while IFS= read -r t; do
    install_to "$t"
    found=1
  done < <(detect_targets)
  if [ "$found" -eq 0 ]; then
    echo "未检测到已知 AI 工具的 skills 目录。请手动指定: bash install.sh <目标目录>" >&2
    echo "例如 WorkBuddy:   bash install.sh ~/.workbuddy/skills" >&2
    echo "例如 Claude Code: bash install.sh ~/.claude/skills" >&2
    echo "例如 Codex:       bash install.sh ~/.codex/skills" >&2
    exit 1
  fi
fi

echo ""
echo "安装完成。用法：对 AI 说「生成我的抖音年度报告」即可。"
echo "首次使用会引导安装官方 CLI (douyin-open-cli) 并扫码授权，只读你的浏览/互动记录，本地生成报告。"

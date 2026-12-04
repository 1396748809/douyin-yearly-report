#!/usr/bin/env python3
"""抖音年度报告 · 真实数据采集器（骨架版）。

职责：
1. 检测/安装官方 CLI `douyin-open-cli`（Windows 走 install.ps1，macOS/Linux 走 install.sh）。
2. 编排扫码登录：auth login --begin 展示二维码 → --complete 完成。
3. 读取本人数据（浏览/互动/直播/关注/搜索等），转换成 data-format.md 定义的规范化 JSON。

安全约束：
- 只读，不调用任何写操作（发布/评论/点赞/取关等）。
- 原始响应只写私有本地临时目录，不进入云模型上下文。
- 不保存 token / 二维码 / 私信。

当前状态：
- 环境检测、CLI 安装、登录编排已实现为确定性步骤。
- 「各子命令的真实返回字段 → 规范化 JSON」的转换函数仍为 TODO，
  需在 P1 阶段实测 douyin-open-cli 各子命令的真实返回结构后填实。
  在此之前，collect.py 会把原始响应转存到 --raw-dir 供人工核对，不会伪造字段。
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

GUIDE_URL = 'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md'
INSTALL_URL_POSIX = 'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/install.sh'
INSTALL_URL_WIN = 'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/install.ps1'

CLI_NAME = 'douyin-open-cli'
# 已知/预期的数据子命令名（待 P1 用 `douyin-open-cli -h` 实测校正）
EXPECTED_SUBCOMMANDS = ('video', 'like', 'favorite', 'comment', 'search', 'live', 'follow')


def which_cli():
    """在 PATH 或已知默认位置查找 CLI，返回绝对路径或 None。"""
    p = shutil.which(CLI_NAME)
    if p:
        return p
    home = Path.home()
    if platform.system() == 'Windows':
        candidates = [
            Path(os.environ.get('LOCALAPPDATA', '')) / 'douyin-open-cli' / 'bin' / f'{CLI_NAME}.exe',
            home / '.local' / 'bin' / f'{CLI_NAME}.exe',
        ]
    else:
        candidates = [home / '.local' / 'bin' / CLI_NAME]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def run(cmd, timeout=120, check=True):
    """执行命令并返回 (returncode, stdout, stderr)。"""
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f'命令失败 {cmd!r}: {r.stderr.strip() or r.stdout.strip()}')
    return r.returncode, r.stdout, r.stderr


def is_windows():
    return platform.system() == 'Windows'


def detect_env():
    info = {
        'os': platform.system(),
        'arch': platform.machine(),
        'python': sys.version.split()[0],
        'cli': which_cli(),
        'tools': {k: shutil.which(k) for k in ('curl', 'git', 'powershell', 'bash')},
    }
    return info


def install_cli(skills_dir=None):
    """按官方指南安装 douyin-open-cli。返回 CLI 路径。"""
    existing = which_cli()
    if existing:
        print(f'[collect] 已检测到 CLI: {existing}')
        return existing

    print('[collect] 未检测到 douyin-open-cli，开始安装（遵循宿主审批）...')
    if not shutil.which('curl'):
        raise RuntimeError('缺少 curl，无法下载官方安装脚本')

    if is_windows():
        # Windows 官方安装流程：下载 install.ps1 后用 PowerShell 执行
        tmp = Path(os.environ.get('TEMP', '.')) / 'douyin-open-cli-install.ps1'
        _, _, err = run(['curl', '--fail', '--location', '--proto', '=https',
                         '--proto-redir', '=https', INSTALL_URL_WIN, '--output', str(tmp)], check=False)
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise RuntimeError(f'下载 install.ps1 失败: {err}')
        ps_args = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(tmp), '-AddToPath']
        if skills_dir:
            ps_args += ['-SkillsDir', str(skills_dir)]
        run(ps_args, timeout=600)
    else:
        tmp_dir = Path('/tmp')
        script = tmp_dir / 'douyin-open-cli-install.sh'
        _, _, err = run(['curl', '--fail', '--location', '--proto', '=https',
                         '--proto-redir', '=https', INSTALL_URL_POSIX, '--output', str(script)], check=False)
        if not script.is_file() or script.stat().st_size == 0:
            raise RuntimeError(f'下载 install.sh 失败: {err}')
        run(['sh', str(script)], timeout=600)

    cli = which_cli()
    if not cli:
        raise RuntimeError('安装后仍无法找到 douyin-open-cli，请检查 PATH（Windows 需重开终端）')
    # 版本自检
    _, out, _ = run([cli, '--version'], check=False)
    print(f'[collect] 安装完成: {cli} ({out.strip()})')
    return cli


def login(cli):
    """扫码登录编排：--begin 展示二维码 → 用户扫码 → --complete。"""
    # 先尝试非阻塞 begin；某些版本可能直接进入登录
    _, out, err = run([cli, 'auth', 'login', '--begin'], check=False)
    print('[collect] 请在抖音官方页面完成扫码授权（二维码路径见下方输出）。')
    print(out or err)
    # 交由宿主 Agent 展示 qr_image_path；这里轮询 --complete
    _, out2, _ = run([cli, 'auth', 'login', '--complete'], check=False)
    return out2


def collect_raw(cli, raw_dir: Path):
    """按官方子命令读取数据，原始响应转存 raw_dir。字段转换待 P1 实测后填实。"""
    raw_dir.mkdir(parents=True, exist_ok=True)
    result = {'cli': cli, 'raw_dir': str(raw_dir), 'subcommands': {}}
    for sub in EXPECTED_SUBCOMMANDS:
        # 子命令与参数待 P1 用 `douyin-open-cli -h` 实测校正
        code, out, err = run([cli, sub, 'list'], check=False)
        f = raw_dir / f'{sub}.json'
        try:
            data = json.loads(out)
            f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            status = 'ok'
        except json.JSONDecodeError:
            f.write_text(out, encoding='utf-8')
            status = 'non-json'
        result['subcommands'][sub] = {'exit': code, 'status': status, 'file': str(f), 'stderr': err[:500]}
        if code != 0:
            result['subcommands'][sub]['status'] = 'failed'
    return result


def to_normalized(raw_dir: Path, year: int, tz: str):
    """TODO(P1): 把 raw_dir 中的真实响应转成 data-format.md 的规范化 JSON。

    目前返回占位结构，events 为空，避免伪造数据。
    P1 实测各子命令真实字段后，在此实现字段映射与分页读取。
    """
    return {
        'source': f'douyin-open-cli (raw: {raw_dir})',
        'coverage': {},
        'events': [],
        'snapshots': {},
        '_note': '采集字段转换未实现（P1 待办），events 为空，请勿当作真实年度报告。',
    }


def main():
    p = argparse.ArgumentParser(description='抖音年度报告数据采集器')
    p.add_argument('--raw-dir', type=Path, default=None, help='原始响应输出目录（默认系统临时目录）')
    p.add_argument('--out', type=Path, default=None, help='规范化 JSON 输出路径')
    p.add_argument('--year', type=int, default=None, help='报告年份')
    p.add_argument('--tz', default='Asia/Shanghai')
    p.add_argument('--skills-dir', type=Path, default=None, help='安装官方 Skill 的目标目录')
    p.add_argument('--skip-install', action='store_true', help='跳过安装，仅用现有 CLI')
    a = p.parse_args()

    env = detect_env()
    print('[collect] 环境:', json.dumps(env, ensure_ascii=False))

    cli = which_cli() if a.skip_install else install_cli(a.skills_dir)
    if not cli:
        print('[collect] 无可用 CLI，请先按官方指南手动安装 douyin-open-cli。', file=sys.stderr)
        return 2

    # 登录状态检测 + 扫码登录（由宿主 Agent 编排展示二维码）
    login(cli)

    raw_dir = a.raw_dir or (Path(os.environ.get('TEMP', '.')) / 'douyin-yearly-report-raw')
    result = collect_raw(cli, raw_dir)
    print('[collect] 原始数据已转存:', json.dumps(result, ensure_ascii=False, indent=2))

    if a.out:
        norm = to_normalized(raw_dir, a.year or 2026, a.tz)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(norm, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'[collect] 规范化 JSON 已写入: {a.out.resolve()}')
    return 0


if __name__ == '__main__':
    sys.exit(main())

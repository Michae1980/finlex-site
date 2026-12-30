"""FinLex MCP + Skill 自包含多端安装器。

支持为 Antigravity（一键安装 Plugin 一体包）、WorkBuddy（装配本地插件包
「财税审计准则」caishui-shenji-zhunze：连接器 + 技能 + 服务端 + 索引库）以及
Claude Code / Cursor / Codex / Claude Desktop / 通用 MCP 客户端输出或安装配置。

仓库内模板文件不含本机绝对路径；仅在本脚本运行写入或打印时动态解析当前路径。
绝不读写 ~/.gemini/config/config.json。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

MCP_DIR = Path(__file__).resolve().parent
SITE_ROOT = MCP_DIR.parent
PLUGIN_SRC = MCP_DIR / "plugin"
SKILL_SRC = MCP_DIR / "skills" / "finlex-advisory" / "SKILL.md"
DEFAULT_DB = MCP_DIR / "data" / "finlex_mcp.db"
DEFAULT_AGY_TARGET = Path.home() / ".gemini" / "config" / "plugins" / "finlex"
DEFAULT_CLAUDE_SKILL = Path.home() / ".claude" / "skills" / "finlex-advisory" / "SKILL.md"
WORKBUDDY_PLUGIN_SRC = PLUGIN_SRC / "workbuddy"
WORKBUDDY_PLUGIN_NAME = "caishui-shenji-zhunze"


def _resolve_python(explicit: str | None) -> Path:
    candidates = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    candidates.extend(
        [
            SITE_ROOT / ".venv" / "bin" / "python",
            MCP_DIR / ".venv" / "bin" / "python",
            Path(sys.executable),
        ]
    )

    for py in candidates:
        if not py.is_file():
            continue
        chk = subprocess.run(
            [str(py), "-c", "import mcp; print('OK')"],
            capture_output=True,
            text=True,
        )
        if chk.returncode == 0:
            # 使用 os.path.abspath 保留 .venv 软链接路径，避免 resolve() 退回系统 python
            return Path(os.path.abspath(py))
    raise RuntimeError("未找到已安装 mcp SDK 的 Python 解释器，请先创建 .venv 并安装 mcp>=1.0.0。")


def _ensure_index(dry_run: bool) -> None:
    if DEFAULT_DB.is_file():
        return
    if not (SITE_ROOT / "site" / "data" / "index.js").is_file():
        raise FileNotFoundError(
            f"未找到索引库 {DEFAULT_DB}，且上级目录无静态 site/data/index.js 可供构建。"
        )
    if dry_run:
        return
    if str(MCP_DIR) not in sys.path:
        sys.path.insert(0, str(MCP_DIR))
    from finlex_mcp.build_index import build_index

    summary = build_index(out_path=DEFAULT_DB)
    print(f"[finlex-mcp] 已自动构建索引库: {summary['documents']} 篇 / {summary['articles']} 条 -> {summary['db_path']}", file=sys.stderr)


def _render_mcp_config(py_exec: Path, server_entry: Path) -> str:
    tpl = (PLUGIN_SRC / "mcp_config.json.template").read_text(encoding="utf-8")
    rendered = (
        tpl.replace("{{FINLEX_PYTHON}}", str(py_exec))
        .replace("{{FINLEX_MCP_SERVER}}", str(server_entry))
    )
    json.loads(rendered)
    return rendered


def _install_antigravity(py_exec: Path, server_entry: Path, dest: Path, dry_run: bool) -> dict:
    target = dest.expanduser().resolve()
    if target.is_symlink():
        raise RuntimeError(f"目标路径是符号链接，已中止以防误改: {target}")

    existing_manifest = target / "plugin.json"
    if existing_manifest.is_file():
        meta = json.loads(existing_manifest.read_text(encoding="utf-8"))
        if meta.get("name") != "finlex":
            raise RuntimeError(f"目标目录已存在其他插件 ({meta.get('name')})，已中止。")

    rendered_cfg = _render_mcp_config(py_exec, server_entry)
    files = [
        str(target / "plugin.json"),
        str(target / "mcp_config.json"),
        str(target / "skills" / "finlex-advisory" / "SKILL.md"),
    ]
    if not dry_run:
        skill_dest = target / "skills" / "finlex-advisory"
        skill_dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PLUGIN_SRC / "plugin.json", target / "plugin.json")
        (target / "mcp_config.json").write_text(rendered_cfg, encoding="utf-8")
        shutil.copy2(SKILL_SRC, skill_dest / "SKILL.md")

    return {
        "target": "antigravity",
        "dry_run": dry_run,
        "dest": str(target),
        "python": str(py_exec),
        "server": str(server_entry),
        "files": files,
        "next_step": "在 Antigravity 中打开 [finlex](customization://finlex) 启用插件（首次新建若未显示请重启一次）。",
    }


def _install_workbuddy(dry_run: bool, dest: Path | None = None) -> dict:
    """装配 WorkBuddy 本地插件包：静态清单来自 plugin/workbuddy/，服务端与索引库取自仓库。"""
    src = WORKBUDDY_PLUGIN_SRC
    if not (src / ".codebuddy-plugin" / "plugin.json").is_file():
        raise FileNotFoundError(f"缺少 WorkBuddy 插件清单: {src}")
    cfg_root = Path(os.environ.get("WORKBUDDY_CONFIG_DIR") or (Path.home() / ".workbuddy"))
    marketplace = cfg_root / "plugins" / "marketplaces" / "workbuddy-plugins-local"
    target = Path(dest).expanduser().resolve() if dest else marketplace / WORKBUDDY_PLUGIN_NAME

    plan = [
        (file_src, target / file_src.relative_to(src))
        for file_src in sorted(src.rglob("*"))
        if file_src.is_file()
    ]
    plan.append((MCP_DIR / "server.py", target / "server" / "server.py"))
    plan.append((DEFAULT_DB, target / "server" / "data" / "finlex_mcp.db"))
    for py in sorted((MCP_DIR / "finlex_mcp").glob("*.py")):
        plan.append((py, target / "server" / "finlex_mcp" / py.name))

    if not dry_run:
        for file_src, file_dst in plan:
            file_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file_src, file_dst)

    return {
        "target": "workbuddy",
        "dry_run": dry_run,
        "dest": str(target),
        "files": [str(dst) for _, dst in plan],
        "next_step": "在 WorkBuddy 插件市场（本地市场 workbuddy-plugins-local）启用「财税审计准则」（caishui-shenji-zhunze）；首次启用需本机有 uv，首次拉起连接器会由 uv 拉取 mcp 包（需联网一次）。",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install or render FinLex MCP + Skill configs for any AI agent.")
    parser.add_argument(
        "--target",
        choices=("antigravity", "workbuddy", "claude-code", "cursor", "codex", "claude-desktop", "print-json"),
        default="antigravity",
        help="Target AI agent/client (default: antigravity)",
    )
    parser.add_argument("--dest", type=Path, default=None, help="Install directory override (Antigravity plugin or WorkBuddy plugin)")
    parser.add_argument("--python", default=None, help="Explicit Python executable with mcp installed")
    parser.add_argument("--apply", action="store_true", help="Copy SKILL.md into target skill directory when supported")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing files")
    args = parser.parse_args(argv)

    py_exec = _resolve_python(args.python)
    server_entry = Path(os.path.abspath(MCP_DIR / "server.py"))
    if not server_entry.is_file():
        raise FileNotFoundError(f"缺少 MCP 入口脚本: {server_entry}")
    _ensure_index(dry_run=args.dry_run)

    if args.target == "antigravity":
        result = _install_antigravity(py_exec, server_entry, args.dest or DEFAULT_AGY_TARGET, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.target == "workbuddy":
        result = _install_workbuddy(dry_run=args.dry_run, dest=args.dest)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    rendered_json = _render_mcp_config(py_exec, server_entry)
    if args.target == "print-json":
        print(rendered_json)
        return 0

    if args.target == "claude-code":
        print("# 1. 添加 MCP（任选其一：写入项目 .mcp.json，或执行下列 CLI）")
        print(f'claude mcp add --transport stdio finlex -- "{py_exec}" "{server_entry}"')
        print("\n# .mcp.json 片段：")
        print(rendered_json)
        if args.apply and not args.dry_run:
            DEFAULT_CLAUDE_SKILL.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SKILL_SRC, DEFAULT_CLAUDE_SKILL)
            print(f"\n# 2. 已复制 Skill 至: {DEFAULT_CLAUDE_SKILL}")
        else:
            print(f"\n# 2. Skill（加 --apply 自动复制）：{SKILL_SRC} -> ~/.claude/skills/finlex-advisory/SKILL.md")
        return 0

    if args.target == "cursor":
        print("# 将以下内容合并至 ~/.cursor/mcp.json 或项目 .cursor/mcp.json：")
        print(rendered_json)
        print(f"\n# 配套 Skill SOP（可放入 .cursor/rules/）：{SKILL_SRC}")
        return 0

    if args.target == "codex":
        print("# 将以下内容追加至 ~/.codex/config.toml：")
        print("[mcp_servers.finlex]")
        print(f'command = "{py_exec}"')
        print(f'args = ["{server_entry}"]')
        print('env = { FINLEX_DB_READONLY = "true" }')
        print(f"\n# 配套 Skill 文件：{SKILL_SRC}")
        return 0

    if args.target == "claude-desktop":
        print("# 将以下 mcpServers.finlex 合并至 Claude Desktop 配置文件（claude_desktop_config.json）：")
        print(rendered_json)
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

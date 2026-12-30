# FinLex MCP + Skill 自包含包（`mcp/`）

本目录集中存放 **FinLex 财税法规通** 的完整 MCP Server、SQLite FTS5 索引构建器、通用 Agent Skill、Antigravity / WorkBuddy Plugin 模板、多端安装脚本与自动化测试。其他 Agent 或开发者只需查看这一个目录即可完成理解、验证或一键自装。

## 目录结构

```text
mcp/
├── README.md                           # 本说明文档
├── pyproject.toml                      # 标准 Python 包元数据（仅依赖 mcp>=1.0.0）
├── server.py                           # MCP Server 入口（STDIO 默认 / 可选 streamable-http）
├── install.py                          # 多端安装与配置生成脚本（Antigravity / WorkBuddy / Claude Code / Cursor / Codex 等）
├── finlex_mcp/
│   ├── __init__.py
│   ├── synonyms.py                     # 35 组简称 + 19 组概念家族 + 准则代号/条号归一化
│   ├── build_index.py                  # 零依赖静态站点 -> SQLite FTS5 索引编译器
│   └── engine.py                       # 只读查询、L1–L5 图谱追链、跨准则对照与引文校验引擎
├── skills/
│   └── finlex-advisory/
│       └── SKILL.md                    # 通用 Agent Skill（两段式查证、四步闭环、L5 与替代链红线）
├── plugin/
│   ├── plugin.json                     # Antigravity Plugin 清单
│   ├── mcp_config.json.template        # 通用 MCP 配置模板（无本机绝对路径）
│   └── workbuddy/                      # WorkBuddy 可发布插件包源文件（财税审计准则）
│       ├── .codebuddy-plugin/plugin.json   # 插件清单（展示名 财税审计准则 + 简介）
│       ├── mcp.json                    # 本地 stdio 连接器配置（uv 拉起 server.py）
│       ├── README.md                   # 组合介绍与实用建议（市场展示页）
│       ├── skills/财税审计准则/SKILL.md   # WorkBuddy 版技能（中文名称）
│       └── ai.workbuddy/assets/icon.svg
│       （server/ 与索引库由 install.py 装配时从总包复制）
├── tests/
│   └── test_mcp_server.py              # 9 项测试（含真实 STDIO JSON-RPC 握手）
└── data/                               # git-ignored（*.db）
    └── finlex_mcp.db                   # 编译后的单文件 SQLite FTS5 索引库
```

## 暴露的 MCP 原语（1 统一只读 Tool + 4 Resources + 3 Prompts）

- **统一只读 Tool（1，仅需一次授权，带 `readOnlyHint=True`）**：`finlex_query(action, params)`
  - 支持 6 种 `action`：`search`、`get_articles`、`trace_graph`、`compare_standards`、`verify_citations`、`recent_updates`
- **Resources（4）**：`finlex://meta/catalog`、`finlex://doc/{doc_id}/outline`、`finlex://compare/{topic_id}`、`finlex://graph/{doc_id}`
- **Prompts（3）**：`finlex_transaction_memo`、`finlex_gaap_reconcile`、`finlex_citation_audit`

## 快速开始

### 1. 准备 Python 环境（仓库根目录执行一次）

```bash
python3 -m venv .venv
.venv/bin/pip install mcp
```

### 2. 构建索引库（每次 `site/` 更新后执行）

```bash
cd mcp
../.venv/bin/python -m finlex_mcp.build_index
```

### 3. 运行测试（含真实 STDIO 握手）

```bash
cd mcp
../.venv/bin/python -m unittest discover -s tests -p "test_mcp_server.py" -v
```

### 4. 安装到任意 Agent

```bash
# Antigravity（安装自定义 Plugin 一体包至 ~/.gemini/config/plugins/finlex/）
../.venv/bin/python install.py --target antigravity

# WorkBuddy（装配本地插件包「财税审计准则」caishui-shenji-zhunze 至 ~/.workbuddy/plugins/marketplaces/workbuddy-plugins-local/）
../.venv/bin/python install.py --target workbuddy

# Claude Code（打印 .mcp.json + CLI，并加 --apply 复制 SKILL.md 至 ~/.claude/skills/）
../.venv/bin/python install.py --target claude-code --apply

# Cursor / Codex / Claude Desktop / 通用 JSON
../.venv/bin/python install.py --target cursor
../.venv/bin/python install.py --target codex
../.venv/bin/python install.py --target claude-desktop
../.venv/bin/python install.py --target print-json
```

> 说明：本脚本绝不修改 `~/.gemini/config/config.json`。安装至 Antigravity 后，请在 **Customizations / Plugins** 页面开启 `finlex`（首次新建目录若未显示请重启一次）。
>
> WorkBuddy 插件标识为 `caishui-shenji-zhunze`，市场展示名「财税审计准则」，内含 1 个 MCP 连接器 + 1 个同名技能，**建议同时启用**；装配后需在 WorkBuddy 插件市场启用并注册（`workbuddy-plugins-local`）。平台要求插件标识与连接器服务名用 kebab-case（故用拼音 `caishui-shenji-zhunze`），对外展示名、连接器展示名与技能名称均为「财税审计准则」。连接器由本机 `uv` 拉起 Python 服务，首次运行需联网拉取 `mcp` 包。发布版介绍见 `plugin/workbuddy/README.md`。

## 跨电脑 / 独立移植

直接拷贝整个 `mcp/` 目录（包含已编译的 `mcp/data/finlex_mcp.db`）到目标机器，无需携带整个 `finlex-site` 静态站：

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python install.py --target print-json
```

如需通过 HTTP 方式接入 Dify / n8n 等工作流：

```bash
../.venv/bin/python server.py --transport streamable-http
```

## 安全与并发

- 默认环境变量 `FINLEX_DB_READONLY=true`，以 SQLite 只读 URI（`?mode=ro`）打开，支持多 Agent / 多会话并发读取。
- 可通过 `FINLEX_DB_PATH` 自定义数据库路径。
- 仓库内全部模板与文档不包含本机绝对路径；仅在运行 `install.py` 时动态渲染本地配置。

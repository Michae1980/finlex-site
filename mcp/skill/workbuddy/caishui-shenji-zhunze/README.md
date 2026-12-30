# 财税审计准则 · 离线技能发布包

WorkBuddy 公共平台的**纯技能**发布版（无 MCP 连接器，个人可发布）。内置中/国际/美国三大体系财税审法规数据与离线检索引擎。

## 内容

```text
caishui-shenji-zhunze/
├── SKILL.md                        # 技能主文档（6 个查证动作命令 + 依据分级红线）
├── README.md                       # 本说明
├── scripts/
│   ├── finlex.py                   # 命令行入口（仅 Python 标准库）
│   └── finlex_mcp/
│       ├── __init__.py
│       ├── engine.py               # 只读查询、L1–L5 图谱、跨准则对照、引用校验
│       └── synonyms.py             # 简称/概念家族/条号归一化
├── data/
│   └── finlex_core.db.xz           # 精简数据库（无 FTS 索引），首次运行自动解压并重建索引
└── LICENSE
```

## 快速开始

```bash
python3 scripts/finlex.py catalog
python3 scripts/finlex.py search "CAS14 总额法" --limit 5
python3 scripts/finlex.py articles 15 --article-nos 第三十四条
python3 scripts/finlex.py graph 15 --tiers L1 L2 L4
python3 scripts/finlex.py compare revenue
python3 scripts/finlex.py verify "CAS 14 第一条" "IAS 30"
python3 scripts/finlex.py updates --limit 5
```

首次运行：从 `data/finlex_core.db.xz`（约 1.7 MB）解压精简库到 `~/.cache/finlex-mcp/`，并从条文重建 FTS5（trigram）全文索引，耗时数秒；之后直接命中缓存。可用 `FINLEX_CACHE_DIR` 指定缓存目录。

## 体积（平台 3 MB 解压限额内）

- 解压后（安装态）约 1.8 MB：数据包 xz 约 1.7 MB + 脚本约 70 KB + 文档。
- 运行时缓存库（含全文索引）约 40 MB，只落在用户缓存目录，不随包分发。

## 与本地插件版的关系

- 本包 = 可公开发布的技能形态：能力等价（6 个查证动作 + 目录），零第三方依赖、零连接器。
- 本地插件 `caishui-shenji-zhunze`（MCP 连接器 + 技能）仍可本机自用；两者可选其一，不建议同时启用以免重复。
- 数据规模（2026-12-25）：520 篇文档、6,965 条款、2,144 条文档关联、8 个对照专题、53 篇增补。

## 数据与免责

内容整理自公开互联网合规资料，仅供学习与工作参考；正式引用请以官方发布文本为准；如有侵权请联系删除。许可证：MIT。

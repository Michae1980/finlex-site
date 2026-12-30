#!/usr/bin/env python3
"""构建「财税审计准则」WorkBuddy 纯技能发布包（平台 3 MB 解压限额内）。

源：本目录 caishui-shenji-zhunze/（SKILL.md、README.md、scripts/finlex.py）
复用：mcp/finlex_mcp/{__init__,engine,synonyms}.py 与 mcp/data/finlex_mcp.db
产物：dist/caishui-shenji-zhunze-skill.zip（顶层目录 caishui-shenji-zhunze/）

数据瘦身：从完整索引库导出无 FTS 的精简库（约 11 MB），xz 压缩后约 1.7 MB；
脚本首次运行时在用户缓存目录重建 FTS5 索引。
"""
from __future__ import annotations

import argparse
import lzma
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MCP_DIR = HERE.parent.parent
SITE_ROOT = MCP_DIR.parent
SKILL_SRC = HERE / "caishui-shenji-zhunze"
DB_SRC = MCP_DIR / "data" / "finlex_mcp.db"
DEFAULT_OUT = HERE / "dist" / "caishui-shenji-zhunze-skill.zip"
PKG_NAME = "caishui-shenji-zhunze"
UNCOMPRESSED_LIMIT = 3_000_000
REUSE_MODULES = ("__init__.py", "engine.py", "synonyms.py")


def build_core_archive(out_xz: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="finlex-skill-") as td:
        slim = Path(td) / "core.db"
        con = sqlite3.connect(str(DB_SRC))
        con.execute("VACUUM INTO ?", (str(slim),))
        con.close()
        c = sqlite3.connect(str(slim))
        c.execute("DROP TABLE IF EXISTS articles_fts")
        c.commit()
        c.execute("VACUUM")
        c.close()
        with open(slim, "rb") as fin, lzma.open(out_xz, "wb", preset=9) as fout:
            shutil.copyfileobj(fin, fout)


def stage_package(stage_root: Path) -> Path:
    pkg = stage_root / PKG_NAME
    (pkg / "scripts" / "finlex_mcp").mkdir(parents=True)
    (pkg / "data").mkdir(parents=True)
    for rel in ("SKILL.md", "README.md", "scripts/finlex.py"):
        shutil.copy2(SKILL_SRC / rel, pkg / rel)
    shutil.copy2(SITE_ROOT / "LICENSE", pkg / "LICENSE")
    for name in REUSE_MODULES:
        shutil.copy2(MCP_DIR / "finlex_mcp" / name, pkg / "scripts" / "finlex_mcp" / name)
    build_core_archive(pkg / "data" / "finlex_core.db.xz")
    return pkg


def zip_package(pkg: Path, out_zip: Path) -> tuple[int, int]:
    files = sorted(p for p in pkg.rglob("*") if p.is_file() and p.name != ".DS_Store" and "__pycache__" not in p.parts)
    total = sum(p.stat().st_size for p in files)
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            z.write(p, f"{PKG_NAME}/{p.relative_to(pkg).as_posix()}")
    return total, len(files)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="输出 zip 路径")
    args = parser.parse_args()

    if not DB_SRC.is_file():
        raise FileNotFoundError(f"缺少索引库: {DB_SRC}（先运行 python3 -m finlex_mcp.build_index）")
    with tempfile.TemporaryDirectory(prefix="finlex-stage-") as td:
        pkg = stage_package(Path(td))
        total, count = zip_package(pkg, args.out)
        for p in sorted(pkg.rglob("*")):
            if p.is_file():
                print(f"  {p.stat().st_size:>10,}  {p.relative_to(pkg).as_posix()}")
    print(f"zip: {args.out} ({args.out.stat().st_size:,} B) | files: {count} | 解压合计: {total:,} B")
    if total > UNCOMPRESSED_LIMIT:
        print(f"FAIL: 解压合计超出平台 3 MB 限额（{total:,} > {UNCOMPRESSED_LIMIT:,}）")
        return 1
    print("OK: 解压合计在 3 MB 限额内")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

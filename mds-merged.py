#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
merge2md.py —— 把按章拆分输出的 Markdown 合并为单个文件

适用于 epub2md.py 默认（非 --single）的输出结构：
    目录/
      index.md
      001-xxx.md
      002-xxx.md
      assets/

用法:
    python merge2md.py                         # 合并当前目录，输出 merged.md
    python merge2md.py ./book-md -o ./book.md
    python merge2md.py ./book-md --no-toc      # 不生成目录
    python merge2md.py ./book-md --keep-links  # 跨章节链接转锚点（默认解包成纯文本）
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

CH_PATTERN = re.compile(r"^(\d+)-(.*)\.md$", re.IGNORECASE)
TITLE_LINE = re.compile(r"^#\s+(.+?)\s*$")
MD_LINK = re.compile(r"(!?)\[([^\]]*)\]\(([^)\s]+?)(?:\s+\"[^\"]*\")?\)")


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #

def slugify(text: str) -> str:
    """GitHub 风格锚点：小写、去标点、空格转连字符（保留中文）。"""
    s = text.strip().lower()
    s = re.sub(r"[^\w\s\-]", "", s)   # \w 在 Python3 下已含中文
    s = re.sub(r"\s+", "-", s)
    return s.strip("-") or "section"


def sort_key(p: Path) -> tuple[int, int, str]:
    m = CH_PATTERN.match(p.name)
    if m:
        return (0, int(m.group(1)), p.name)
    return (1, 0, p.name)


def split_title(text: str, path: Path) -> tuple[str, str]:
    """提取章节标题：优先首行 `# 标题`，否则用文件名去编号。"""
    lines = text.splitlines()
    if lines:
        m = TITLE_LINE.match(lines[0])
        if m:
            return m.group(1), "\n".join(lines[1:]).lstrip("\n")
    m = CH_PATTERN.match(path.name)
    return (m.group(2) if m else path.stem), text


def guess_title(src: Path) -> str:
    idx = src / "index.md"
    if idx.is_file():
        for line in idx.read_text(encoding="utf-8").splitlines():
            m = TITLE_LINE.match(line)
            if m:
                return m.group(1)
    return src.name


def discover(src: Path, out: Path) -> list[Path]:
    all_md = [
        p for p in src.glob("*.md")
        if p.resolve() != out and p.name.lower() != "index.md"
    ]
    numbered = [p for p in all_md if CH_PATTERN.match(p.name)]
    files = numbered if numbered else all_md
    files.sort(key=sort_key)
    return files


# --------------------------------------------------------------------------- #
# 链接重写
# --------------------------------------------------------------------------- #

def rewrite_links(text: str, anchor_map: dict[str, str], keep_links: bool) -> str:
    """
    - 图片 / 外部链接 / 纯锚点：原样保留
    - 指向其他章节 .md 的链接：默认解包成纯文本；keep_links=True 时改为锚点
    """
    def repl(m: re.Match) -> str:
        bang, label, url = m.group(1), m.group(2), m.group(3)
        if bang:  # 图片，保持相对路径不变
            return m.group(0)
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:", url) or url.startswith("#") or url.startswith("//"):
            return m.group(0)

        path_part, _, _frag = url.partition("#")
        name = Path(unquote(path_part)).name
        anchor = anchor_map.get(name)
        if anchor is None:
            return m.group(0)
        return f"[{label}](#{anchor})" if keep_links else label

    return MD_LINK.sub(repl, text)


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="把按章拆分的 Markdown 合并为单个文件",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument("src_dir", nargs="?", default=".", help="章节 .md 所在目录")
    ap.add_argument("-o", "--output", help="输出文件（默认 <src_dir>/merged.md）")
    ap.add_argument("--title", help="合并文件的标题（默认取 index.md 首行或目录名）")
    ap.add_argument("--no-toc", action="store_true", help="不生成目录")
    ap.add_argument("--keep-links", action="store_true",
                    help="跨章节链接转为锚点（默认解包成纯文本）")
    ap.add_argument("--separator", default="---", help="章节之间的分隔符")
    args = ap.parse_args(argv)

    src = Path(args.src_dir).expanduser().resolve()
    if not src.is_dir():
        sys.exit(f"目录不存在: {src}")

    out = (Path(args.output).expanduser().resolve()
           if args.output else src / "merged.md")
    if out.parent != src:
        print("警告: 输出文件不在源目录下，图片等相对路径可能失效", file=sys.stderr)

    files = discover(src, out)
    if not files:
        sys.exit("没有找到可合并的 .md 文件")

    # 第一遍：读取 + 提取标题
    chapters: list[tuple[Path, str, str]] = []
    for p in files:
        title, body = split_title(p.read_text(encoding="utf-8"), p)
        chapters.append((p, title, body))

    anchor_map = {p.name: slugify(title) for p, title, _ in chapters}

    # 第二遍：重写链接
    processed: list[tuple[Path, str, str]] = []
    for p, title, body in chapters:
        body = rewrite_links(body, anchor_map, args.keep_links)
        processed.append((p, title, body))

    # 组装
    title = args.title or guess_title(src)

    header_parts = [f"# {title}\n"]
    if not args.no_toc and len(processed) > 1:
        toc = ["## 目录\n"]
        for _, t, _ in processed:
            line = f"- [{t}](#{slugify(t)})" if args.keep_links else f"- {t}"
            toc.append(line)
        header_parts.append("\n".join(toc))

    blocks: list[str] = []
    for _, t, body in processed:
        if TITLE_LINE.match(body.splitlines()[0]) if body.splitlines() else False:
            blocks.append(body.rstrip())          # 章节内已有标题
        else:
            blocks.append(f"# {t}\n\n{body.rstrip()}")

    text = "\n\n".join(header_parts) + "\n\n"
    text += f"\n\n{args.separator}\n\n".join(blocks) + "\n"

    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"已合并 {len(processed)} 个章节 -> {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
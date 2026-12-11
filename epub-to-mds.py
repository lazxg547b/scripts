#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
epub2md.py —— 将「已解压」的 EPUB 目录转换为 Markdown

依赖:
    pip install beautifulsoup4 markdownify

用法:
    python epub2md.py ./解压后的书 -o ./输出目录
    python epub2md.py ./解压后的书 --single            # 合并为一个 book.md
    python epub2md.py ./解压后的书 --assets-dir img    # 图片目录改名为 img
    python epub2md.py ./解压后的书 --parser lxml       # 若已安装 lxml，解析更快

输出结构（默认）:
    输出目录/
      index.md            # 目录
      001-第一章.md
      002-第二章.md
      assets/             # 图片等资源
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import unicodedata
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

try:
    from bs4 import BeautifulSoup
    from markdownify import markdownify as to_markdown
except ImportError as exc:  # pragma: no cover
    sys.exit(f"缺少依赖: {exc.name}\n请运行:  pip install beautifulsoup4 markdownify")


# --------------------------------------------------------------------------- #
# 常量
# --------------------------------------------------------------------------- #

NS = {
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
}

HTML_TYPES = {
    "application/xhtml+xml",
    "application/xhtml",
    "text/html",
    "application/xml",
    "text/xml",
}

INVALID_FS = re.compile(r'[<>:"/\\|?*#%\x00-\x1f]')
URL_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:")

_CI_CACHE: dict[Path, Path | None] = {}


# --------------------------------------------------------------------------- #
# 数据结构
# --------------------------------------------------------------------------- #

@dataclass
class ManifestItem:
    id: str
    href: str
    media_type: str
    path: Path | None


@dataclass
class Chapter:
    item: ManifestItem
    text: str
    title: str
    out_name: str = ""


# --------------------------------------------------------------------------- #
# 通用小工具
# --------------------------------------------------------------------------- #

def safe_name(text: str, max_len: int = 60) -> str:
    """把任意文本变成安全的文件名片段。"""
    s = unicodedata.normalize("NFC", text or "")
    s = INVALID_FS.sub("", s)
    s = re.sub(r"\s+", "-", s).strip("-.")
    s = re.sub(r"-{2,}", "-", s)
    if len(s) > max_len:
        s = s[:max_len].rstrip("-.")
    return s or "untitled"


def _is_external(url: str) -> bool:
    return bool(URL_SCHEME.match(url)) or url.startswith("//")


def _rel_key(path: Path, root: Path) -> str:
    """返回相对于书根目录的 POSIX 风格路径，作为统一 key。"""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return ""


def _case_insensitive_lookup(target: Path, root: Path) -> Path | None:
    """EPUB 里偶有大小写不一致的 href，这里逐级做不区分大小写的回退查找。"""
    cached = _CI_CACHE.get(target)
    if cached is not None or target in _CI_CACHE:
        return cached
    result: Path | None = None
    try:
        rel = target.relative_to(root.resolve())
    except ValueError:
        rel = None
    if rel is not None:
        cur = root.resolve()
        for part in rel.parts:
            if not cur.is_dir():
                cur = None
                break
            match = None
            low = part.lower()
            for entry in cur.iterdir():
                if entry.name.lower() == low:
                    match = entry
                    break
            if match is None:
                cur = None
                break
            cur = match
        if cur is not None and cur.is_file():
            result = cur
    _CI_CACHE[target] = result
    return result


def _resolve_ref(base_dir: Path, ref: str, root: Path) -> Path | None:
    """把相对引用解析为绝对路径（忽略锚点/查询串，处理 URL 编码）。"""
    ref = urllib.parse.unquote(ref.split("#", 1)[0].split("?", 1)[0]).strip()
    if not ref:
        return None
    target = base_dir / ref
    try:
        target = target.resolve()
    except OSError:
        return None
    if target.is_file():
        return target
    return _case_insensitive_lookup(target, root)


def read_text(path: Path) -> str:
    """按 XML 声明里给出的编码读取文本，失败时回退 utf-8。"""
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    m = re.match(rb'<\?xml[^>]*encoding=["\']([\w.\-]+)["\']', raw[:256])
    enc = m.group(1).decode("ascii") if m else "utf-8"
    try:
        return raw.decode(enc, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def extract_title(soup: BeautifulSoup, fallback: str) -> str:
    """优先取正文里的标题标签，其次取 <title>。"""
    for tag in ("h1", "h2", "h3", "h4"):
        el = soup.find(tag)
        if el:
            t = el.get_text(" ", strip=True)
            if t:
                return t
    el = soup.find("title")
    if el:
        t = el.get_text(" ", strip=True)
        if t:
            return t
    return fallback


def clean_markdown(md: str) -> str:
    md = md.replace("\u00a0", " ").replace("\u200b", "")
    md = "\n".join(line.rstrip() for line in md.splitlines())
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip() + "\n"


# --------------------------------------------------------------------------- #
# EPUB 解析
# --------------------------------------------------------------------------- #

def _find_opf(root: Path) -> Path:
    container = root / "META-INF" / "container.xml"
    if container.is_file():
        try:
            tree = ET.parse(container)
            el = tree.find(".//container:rootfile", NS)
            if el is not None:
                full = el.get("full-path")
                if full:
                    p = root / urllib.parse.unquote(full)
                    if p.is_file():
                        return p
        except ET.ParseError:
            pass
    for p in sorted(root.rglob("*.opf")):
        return p
    raise SystemExit(f"在 {root} 中找不到 .opf 文件，确认这是已解压的 EPUB 目录")


def _find_text(el, tag: str) -> str | None:
    node = el.find(f".//{tag}", NS)
    if node is not None and node.text:
        return node.text.strip()
    return None


class Book:
    def __init__(self, root: Path):
        self.root = root.resolve()
        if not self.root.is_dir():
            raise SystemExit(f"目录不存在: {self.root}")

        self.opf_path = _find_opf(self.root)
        self.opf_dir = self.opf_path.parent
        self.manifest: dict[str, ManifestItem] = {}
        self.spine: list[str] = []
        self.title = self.root.name
        self.creator: str | None = None
        self.language: str | None = None
        self._parse()

    def _parse(self) -> None:
        opf = ET.parse(self.opf_path).getroot()

        self.title = (_find_text(opf, "dc:title") or self.root.name).strip()
        self.creator = _find_text(opf, "dc:creator")
        self.language = _find_text(opf, "dc:language")

        for el in opf.findall(".//opf:manifest/opf:item", NS):
            item_id, href = el.get("id"), el.get("href")
            if not item_id or not href:
                continue
            self.manifest[item_id] = ManifestItem(
                id=item_id,
                href=href,
                media_type=(el.get("media-type") or "").lower(),
                path=self.resolve(href),
            )

        for el in opf.findall(".//opf:spine/opf:itemref", NS):
            idref = el.get("idref")
            if idref and idref in self.manifest:
                self.spine.append(idref)

        if not self.spine:  # 兜底：没有 spine 就按 manifest 顺序取 HTML
            self.spine = [i.id for i in self.manifest.values() if _is_html(i)]

    def resolve(self, href: str) -> Path | None:
        raw = urllib.parse.unquote(href.split("#", 1)[0].strip())
        if not raw:
            return None
        target = self.opf_dir / raw
        try:
            target = target.resolve()
        except OSError:
            return None
        if target.is_file():
            return target
        return _case_insensitive_lookup(target, self.root)


def _is_html(item: ManifestItem) -> bool:
    if item.path is None:
        return False
    if item.media_type in HTML_TYPES:
        return True
    return item.path.suffix.lower() in {".xhtml", ".html", ".htm", ".xml"}


# --------------------------------------------------------------------------- #
# 资源（图片）管理
# --------------------------------------------------------------------------- #

class AssetManager:
    def __init__(self, out_dir: Path, assets_rel: str):
        self.assets_rel = assets_rel.strip("/") or "assets"
        self.dir = out_dir / self.assets_rel
        self._map: dict[Path, str] = {}
        self._used: set[str] = set()
        self.count = 0

    def add(self, src: Path) -> str:
        src = src.resolve()
        if src in self._map:
            return self._map[src]

        name = safe_name(src.name, 80)
        if not Path(name).suffix:
            name += src.suffix
        if name in self._used:
            stem, suffix = Path(name).stem, Path(name).suffix
            i = 2
            while f"{stem}-{i}{suffix}" in self._used:
                i += 1
            name = f"{stem}-{i}{suffix}"

        self._used.add(name)
        self.dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, self.dir / name)

        rel = f"{self.assets_rel}/{name}"
        self._map[src] = rel
        self.count += 1
        return rel


# --------------------------------------------------------------------------- #
# HTML -> Markdown
# --------------------------------------------------------------------------- #

def _local_asset_src(src: str, doc_dir: Path, book: Book, assets: AssetManager) -> str | None:
    if not src:
        return None
    if _is_external(src):
        return src  # 远程资源保持原样
    target = _resolve_ref(doc_dir, src, book.root)
    if target is None:
        return None
    return assets.add(target)


def _rewrite_media(body, doc_dir: Path, book: Book, assets: AssetManager) -> None:
    for img in body.find_all("img"):
        new = _local_asset_src((img.get("src") or "").strip(), doc_dir, book, assets)
        if new is None:
            img.decompose()
            continue
        img["src"] = new
        for attr in ("srcset", "sizes", "width", "height", "loading"):
            img.attrs.pop(attr, None)

    # SVG 里的 <image xlink:href="..."> 换成普通 <img>
    for node in body.find_all("image"):
        src = (node.get("xlink:href") or node.get("href") or "").strip()
        new = _local_asset_src(src, doc_dir, book, assets)
        if new is None:
            node.decompose()
            continue
        tag = body.new_tag("img", src=new)
        node.replace_with(tag)


def _rewrite_links(body, doc_dir: Path, book: Book,
                   chapter_map: dict[str, str], single_file: bool) -> None:
    to_unwrap = []
    for a in body.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith("#") or _is_external(href):
            continue

        target_part, _, frag = href.partition("#")
        target = _resolve_ref(doc_dir, target_part, book.root)
        if target is None:
            continue

        out_name = chapter_map.get(_rel_key(target, book.root))
        if out_name is None:
            continue

        if single_file:
            to_unwrap.append(a)
        else:
            a["href"] = out_name + (f"#{frag}" if frag else "")

    for a in to_unwrap:
        a.unwrap()


def convert_chapter(html_text: str, doc_path: Path, book: Book,
                    chapter_map: dict[str, str], assets: AssetManager,
                    parser: str, single_file: bool) -> str:
    soup = BeautifulSoup(html_text, parser)
    for tag in soup.find_all(["script", "style", "noscript", "head"]):
        tag.decompose()

    body = soup.body or soup
    doc_dir = doc_path.parent

    _rewrite_media(body, doc_dir, book, assets)
    _rewrite_links(body, doc_dir, book, chapter_map, single_file)

    md = to_markdown(
        str(body),
        heading_style="ATX",
        bullets="-",
        newline_style="BACKSLASH",
    )
    return clean_markdown(md)


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="把已解压的 EPUB 目录转换为 Markdown",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument("epub_dir", nargs="?", default=".", help="已解压的 EPUB 根目录（默认当前目录）")
    ap.add_argument("-o", "--output", help="输出目录（默认 <书名>-md）")
    ap.add_argument("--single", action="store_true", help="合并为单个 Markdown 文件")
    ap.add_argument("--assets-dir", default="assets", help="资源输出子目录名")
    ap.add_argument("--parser", default="html.parser",
                    choices=["html.parser", "lxml", "html5lib"], help="BeautifulSoup 解析器")
    ap.add_argument("-q", "--quiet", action="store_true", help="不输出进度")
    args = ap.parse_args(argv)

    def log(msg: str) -> None:
        if not args.quiet:
            print(msg, file=sys.stderr)

    book = Book(Path(args.epub_dir))
    log(f"书名: {book.title}")
    if book.creator:
        log(f"作者: {book.creator}")

    out_dir = (Path(args.output).expanduser().resolve()
               if args.output else Path.cwd() / (safe_name(book.title, 60) + "-md"))
    out_dir.mkdir(parents=True, exist_ok=True)
    assets = AssetManager(out_dir, args.assets_dir)

    # ---------- 第一遍：扫描章节，确定文件名 ----------
    chapters: list[Chapter] = []
    for idref in book.spine:
        item = book.manifest.get(idref)
        if item is None or not _is_html(item):
            continue
        text = read_text(item.path)
        soup = BeautifulSoup(text, args.parser)
        title = extract_title(soup, item.path.stem)
        chapters.append(Chapter(item=item, text=text, title=title))

    if not chapters:
        raise SystemExit("没有找到可转换的正文文件")

    for i, ch in enumerate(chapters, 1):
        ch.out_name = f"{i:03d}-{safe_name(ch.title, 50)}.md"

    chapter_map: dict[str, str] = {}
    for ch in chapters:
        key = _rel_key(ch.item.path, book.root)
        if key:
            chapter_map[key] = ch.out_name

    # ---------- 第二遍：转换 ----------
    converted: list[tuple[Chapter, str]] = []
    for ch in chapters:
        log(f"转换 {ch.item.href}")
        md_text = convert_chapter(
            ch.text, ch.item.path, book, chapter_map, assets, args.parser, args.single
        )
        converted.append((ch, md_text))

    # ---------- 写出 ----------
    if args.single:
        parts = [f"# {book.title}\n"]
        if book.creator:
            parts.append(f"> 作者：{book.creator}\n")
        if book.language:
            parts.append(f"> 语言：{book.language}\n")
        for ch, md_text in converted:
            if not md_text.lstrip().startswith("#"):
                parts.append(f"# {ch.title}\n")
            parts.append(md_text)
        target = out_dir / "book.md"
        target.write_text("\n\n---\n\n".join(parts).strip() + "\n", encoding="utf-8")
        log(f"已写出 {target}")
    else:
        lines = [f"# {book.title}\n"]
        if book.creator:
            lines.append(f"> 作者：{book.creator}\n")
        lines.append("## 目录\n")
        for ch, md_text in converted:
            (out_dir / ch.out_name).write_text(md_text, encoding="utf-8")
            lines.append(f"- [{ch.title}]({ch.out_name})")
        (out_dir / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        log(f"已写出 {len(converted)} 个章节文件 + index.md")

    log(f"完成，输出目录: {out_dir}（复制资源 {assets.count} 个）")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
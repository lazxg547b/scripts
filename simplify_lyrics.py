#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
simplify_lyrics.py

简化 TXT 歌词中的重复段落，用 [段落A]、[段落B]、[重复段落A]... 标记。

规则：
1. 同一首歌内，重复出现的段落第一次出现用 [段落X] ... [结束段落X] 包裹，
   后续出现替换为 [重复段落X]。
2. 字母按首次出现位置排序分配：A、B、C...
3. 只出现一次的段落原样保留。
4. metadata 行、空行、## / ### 标题行原样保留。
5. 支持段内重复子段检测（副歌检测）。

用法：
python simplify_lyrics.py input.txt output.txt
python simplify_lyrics.py input.txt
python simplify_lyrics.py input.txt --no-subseg
"""

import re
import sys
import string
from pathlib import Path

# ============ 配置 ============

MIN_BLOCK_LINES = 2         # 段落至少几行才参与重复识别
DETECT_SUBSEG = True        # 是否检测段内重复子段
MIN_SUBSEG_LINES = 2        # 子段最小行数
MAX_SUBSEG_LINES = 100        # 子段最大行数（超过则视为长段落，不拆分）

META_KEYWORDS = {
    "作词", "作曲", "编曲", "制作人", "主唱录音棚", "录音师", "伴唱",
    "鼓", "吉他", "贝斯", "打击乐", "弦乐编写", "弦乐", "弦乐录音",
    "混音", "母带工程师", "母带室", "监制", "企划", "录音",
    "和声编写", "和声", "OP", "SP", "制作助理", "键盘",
}

META_RE = re.compile(r'^\s*([^:：]+?)\s*[:：]')


# ============ 工具 ============

def is_meta_line(line):
    m = META_RE.match(line)
    if not m:
        return False
    key = m.group(1).strip()
    parts = re.split(r'[/／]', key)
    return any(p.strip() in META_KEYWORDS for p in parts)


def letter_name(idx):
    result = ""
    n = idx
    while True:
        result = string.ascii_uppercase[n % 26] + result
        n = n // 26 - 1
        if n < 0:
            break
    return result


# ============ 重复检测 ============

def find_repeat_units(body):
    """
    在 body 中找重复单元。
    body: 歌曲的行列表（### 之后的所有行）。
    返回 units 列表，每个 unit 是 dict:
        {'length': int, 'occurrences': [(body_start, length), ...]}
    """
    lines = []  # [(body_idx, content)]
    for i, line in enumerate(body):
        s = line.strip()
        if s and not is_meta_line(line):
            lines.append((i, s))

    n = len(lines)
    if n < MIN_SUBSEG_LINES * 2:
        return []

    def consecutive(idx1, idx2):
        a, b = min(idx1, idx2), max(idx1, idx2)
        for k in range(a + 1, b):
            if not body[k].strip():
                return False
        return True

    matches = []  # (L, a, b)  a,b 是 lines 索引
    for a in range(n):
        for b in range(a + 1, n):
            if lines[a][1] != lines[b][1]:
                continue
            L = 1
            while a + L < n and b + L < n:
                if lines[a + L][1] != lines[b + L][1]:
                    break
                if not consecutive(lines[a + L - 1][0], lines[a + L][0]):
                    break
                if not consecutive(lines[b + L - 1][0], lines[b + L][0]):
                    break
                L += 1
            if L < MIN_SUBSEG_LINES:
                continue
            if L > MAX_SUBSEG_LINES:
                continue
            can_extend = False
            if a > 0 and b > 0:
                if lines[a - 1][1] == lines[b - 1][1]:
                    if consecutive(lines[a - 1][0], lines[a][0]) and \
                       consecutive(lines[b - 1][0], lines[b][0]):
                        can_extend = True
            if not can_extend:
                matches.append((L, a, b))

    if not matches:
        return []

    matches.sort(key=lambda x: -x[0])
    used = set()
    units = []

    for L, a, b in matches:
        range_a = set(range(a, a + L))
        range_b = set(range(b, b + L))
        if range_a & used or range_b & used:
            continue

        starts = [a, b]
        used |= range_a
        used |= range_b

        for c in range(n - L + 1):
            if c in used:
                continue
            match = True
            for d in range(L):
                if lines[c + d][1] != lines[a + d][1]:
                    match = False
                    break
                if d > 0 and not consecutive(lines[c + d - 1][0], lines[c + d][0]):
                    match = False
                    break
            if match:
                range_c = set(range(c, c + L))
                if range_c & used:
                    continue
                used |= range_c
                starts.append(c)

        body_occs = sorted((lines[s][0], L) for s in starts)
        units.append({'length': L, 'occurrences': body_occs})

    return units


def apply_units(body, units):
    if not units:
        return list(body)

    units.sort(key=lambda u: u['occurrences'][0][0])
    for i, u in enumerate(units):
        u['letter'] = letter_name(i)

    span = {}
    for u in units:
        for oi, (start, length) in enumerate(u['occurrences']):
            for k in range(start, start + length):
                span[k] = (u, oi)

    out = []
    i = 0
    while i < len(body):
        if i in span:
            u, oi = span[i]
            if oi == 0:
                out.append(f"[段落{u['letter']}]")
                out.extend(body[i:i + u['length']])
                out.append(f"[结束段落{u['letter']}]")
            else:
                out.append(f"[重复段落{u['letter']}]")
            i += u['length']
        else:
            out.append(body[i])
            i += 1

    return out


# ============ 歌曲处理 ============

def process_song_block(block):
    header = block[0]
    body = block[1:]
    units = find_repeat_units(body) if DETECT_SUBSEG else []
    new_body = apply_units(body, units)
    return [header] + new_body


def process_lines(lines):
    out = []
    i = 0
    while i < len(lines):
        if lines[i].startswith("### "):
            j = i + 1
            while j < len(lines) and not (
                lines[j].startswith("### ") or lines[j].startswith("## ")
            ):
                j += 1
            out.extend(process_song_block(lines[i:j]))
            i = j
        else:
            out.append(lines[i])
            i += 1
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}

    if not args:
        print("用法: python simplify_lyrics.py 输入.txt [输出.txt] [--no-subseg]", file=sys.stderr)
        sys.exit(1)

    global DETECT_SUBSEG
    if "--no-subseg" in flags:
        DETECT_SUBSEG = False

    input_path = Path(args[0])
    output_path = (
        Path(args[1]) if len(args) >= 2
        else input_path.with_name(input_path.stem + ".simplified" + input_path.suffix)
    )

    text = input_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    result = process_lines(lines)
    output_path.write_text("\n".join(result) + "\n", encoding="utf-8")
    print(f"已输出: {output_path}")


if __name__ == "__main__":
    main()
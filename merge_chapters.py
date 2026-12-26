#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
根据序号合并当前目录下的txt文件
文件名格式：第一章-开端.txt、第二章-发展.txt、第十章-高潮.txt ...
支持中文数字（一、二、三……十、十一、二十一、一百等）
合并时可在每个文件前插入其文件名作为标题
用法：把脚本放到目标目录，直接运行 python merge_txt.py
"""

import re
import argparse
from pathlib import Path


# 中文数字映射
CN_NUM = {
    '零': 0, '〇': 0,
    '一': 1, '二': 2, '三': 3, '四': 4, '五': 5,
    '六': 6, '七': 7, '八': 8, '九': 9,
    '十': 10, '百': 100, '千': 1000, '万': 10000,
}

CN_UNIT = {'十': 10, '百': 100, '千': 1000, '万': 10000}


def cn_to_int(cn_str):
    """中文数字转阿拉伯数字，支持 一、十、十一、二十一、一百零一 等"""
    if not cn_str:
        return None
    if cn_str.isdigit():
        return int(cn_str)
    if cn_str.startswith('十'):
        cn_str = '一' + cn_str

    total = 0
    section = 0
    number = 0

    for ch in cn_str:
        if ch in CN_NUM and CN_NUM[ch] < 10:
            number = CN_NUM[ch]
        elif ch in CN_UNIT:
            unit = CN_UNIT[ch]
            if unit == 10000:
                section = (section + number) * unit
                total += section
                section = 0
                number = 0
            else:
                if number == 0:
                    number = 1
                section += number * unit
                number = 0
        elif ch in ('零', '〇'):
            continue
        else:
            return None

    return total + section + number


def extract_number(filename):
    """提取文件名中 第XX章 的序号，如 第一章-开端.txt -> 1"""
    match = re.match(r'^第([零〇一二三四五六七八九十百千万\d]+)章', filename)
    if not match:
        return None
    return cn_to_int(match.group(1))


def merge_txt_files(output_file='merged.txt', pattern='*.txt', encoding='utf-8',
                    separator='\n', reverse=False, add_title=True,
                    title_format='{name}\n'):
    input_path = Path('.')
    output_path = Path(output_file).resolve()

    files = list(input_path.glob(pattern))
    files = [f for f in files if f.resolve() != output_path]

    numbered = []
    non_numbered = []
    for f in files:
        num = extract_number(f.name)
        if num is not None:
            numbered.append((num, f))
        else:
            non_numbered.append(f)

    numbered.sort(key=lambda x: x[0], reverse=reverse)
    non_numbered.sort(key=lambda x: x.name, reverse=reverse)
    ordered_files = [f for _, f in numbered] + non_numbered

    if not ordered_files:
        print(f"警告：当前目录未找到匹配 {pattern} 的文件")
        return

    print(f"找到 {len(ordered_files)} 个文件，合并顺序：")
    for num, f in numbered:
        print(f"  [第{num}章] {f.name}")
    for f in non_numbered:
        print(f"  [无序号] {f.name}")

    with open(output_file, 'w', encoding=encoding) as out:
        for i, f in enumerate(ordered_files):
            # 插入文件名作为标题（去掉 .txt 后缀）
            if add_title:
                title = f.stem  # 例如 "第一章-开端"
                out.write(title_format.format(name=title))
                if not title.endswith('\n') and not title_format.endswith('\n'):
                    out.write('\n')

            try:
                with open(f, 'r', encoding=encoding) as inp:
                    content = inp.read()
            except UnicodeDecodeError:
                with open(f, 'r', encoding='gbk', errors='ignore') as inp:
                    content = inp.read()

            out.write(content)

            # 文件之间加分隔符
            if i < len(ordered_files) - 1 and separator:
                if not content.endswith('\n'):
                    out.write('\n')
                out.write(separator)

    print(f"\n合并完成：{output_file}")
    print(f"共合并 {len(ordered_files)} 个文件")


def main():
    parser = argparse.ArgumentParser(description='根据序号合并当前目录下的txt文件（格式：第一章-开端.txt）')
    parser.add_argument('-o', '--output', default='merged.txt', help='输出文件（默认 merged.txt）')
    parser.add_argument('-p', '--pattern', default='*.txt', help='文件匹配模式（默认 *.txt）')
    parser.add_argument('-e', '--encoding', default='utf-8', help='文件编码（默认 utf-8）')
    parser.add_argument('-s', '--separator', default='\n', help='文件间分隔符（默认换行）')
    parser.add_argument('--reverse', action='store_true', help='倒序合并')
    parser.add_argument('--no-title', action='store_true', help='不插入文件名作为标题')
    parser.add_argument('--title-format', default='{name}\n', help='标题格式，{name}为文件名（默认 "{name}\\n"）')
    parser.add_argument('--dry-run', action='store_true', help='仅预览，不实际合并')

    args = parser.parse_args()

    if args.dry_run:
        files = list(Path('.').glob(args.pattern))
        numbered = [(extract_number(f.name), f) for f in files]
        numbered = [(n, f) for n, f in numbered if n is not None]
        numbered.sort(key=lambda x: x[0], reverse=args.reverse)
        print("合并顺序预览：")
        for n, f in numbered:
            print(f"  [第{n}章] {f.name}")
        return

    merge_txt_files(
        output_file=args.output,
        pattern=args.pattern,
        encoding=args.encoding,
        separator=args.separator,
        reverse=args.reverse,
        add_title=not args.no_title,
        title_format=args.title_format
    )


if __name__ == '__main__':
    main()
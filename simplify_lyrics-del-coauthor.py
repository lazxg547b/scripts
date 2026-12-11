import re
import sys
from pathlib import Path

# 保留：作词、作曲、编曲、词、曲
# 支持：作词 : 王雅君 / 作曲：林俊杰 / 编曲 MUSIC ARRANGEMENT：Tat Tong
KEEP_CREDIT_RE = re.compile(
    r'^\s*(?:作词|作曲|编曲|词|曲)(?:\s+[^:：]*)?\s*[:：]'
)

# 冒号：中文冒号或英文冒号
COLON_RE = re.compile(r'[:：]')

# 可选：删除“歌名 - 歌手”这种行
SONG_ARTIST_RE = re.compile(r'^\s*.+?\s+-\s+.+?\s*$')


def clean_lyrics(text: str) -> str:
    lines = text.splitlines()
    blocks = []
    current = None

    # 按 ### 标题分块
    for line in lines:
        if line.strip().startswith('###'):
            if current is not None:
                blocks.append(current)
            current = {'title': line.rstrip(), 'lines': []}
        else:
            if current is None:
                current = {'title': '', 'lines': []}
            current['lines'].append(line.rstrip())

    if current is not None:
        blocks.append(current)

    output_blocks = []

    for block in blocks:
        credits = []
        lyrics = []
        seen_credits = set()

        for line in block['lines']:
            s = line.strip()

            if not s:
                lyrics.append('')
                continue

            # 使用冒号查找作者/制作信息
            if COLON_RE.search(line):
                # 只保留 作词/作曲/编曲/词/曲
                if KEEP_CREDIT_RE.match(line):
                    if s not in seen_credits:
                        seen_credits.add(s)
                        credits.append(line.rstrip())
                # 其他含冒号的行全部删除
                continue

            # 可选：删除“歌名 - 歌手”
            if SONG_ARTIST_RE.match(line):
                continue

            lyrics.append(line.rstrip())

        # 清理连续空行、首尾空行
        cleaned_lyrics = []
        for line in lyrics:
            if line.strip() == '' and (
                not cleaned_lyrics or cleaned_lyrics[-1].strip() == ''
            ):
                continue
            cleaned_lyrics.append(line)

        while cleaned_lyrics and cleaned_lyrics[0].strip() == '':
            cleaned_lyrics.pop(0)
        while cleaned_lyrics and cleaned_lyrics[-1].strip() == '':
            cleaned_lyrics.pop()

        out_lines = []
        if block['title']:
            out_lines.append(block['title'])

        out_lines.extend(credits)

        if credits and cleaned_lyrics:
            out_lines.append('')

        out_lines.extend(cleaned_lyrics)
        output_blocks.append('\n'.join(out_lines).strip())

    return '\n\n'.join(output_blocks).strip() + '\n'


if __name__ == '__main__':
    if len(sys.argv) != 3:
        print('用法: python clean_lyrics.py 输入.txt 输出.txt')
        sys.exit(1)

    input_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2])

    text = input_path.read_text(encoding='utf-8')
    result = clean_lyrics(text)
    output_path.write_text(result, encoding='utf-8')

    print(f'已生成: {output_path}')
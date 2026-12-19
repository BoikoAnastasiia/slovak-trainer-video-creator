#!/usr/bin/env python3
"""
Видео-тренажёр в стиле ddPoliglot:
  русская фраза (голос + текст) -> пауза на ответ -> словацкая фраза (текст + голос, 2 раза)

Запуск:
  python3 make_trainer.py phrases.txt trener.mp4

Формат phrases.txt — одна пара на строку:
  Где здесь остановка? | Kde je tu zastávka?
Пустые строки и строки, начинающиеся с #, пропускаются.
"""
import argparse
import asyncio
import os
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

# ---------- настройки ----------
W, H = 1280, 720
BG = (24, 32, 52)
RU_COLOR = (200, 210, 230)
SK_COLOR = (255, 214, 102)
NUM_COLOR = (120, 135, 165)

RU_VOICE = "ru-RU-SvetlanaNeural"
SK_VOICE = "sk-SK-ViktoriaNeural"   # мужской: sk-SK-LukasNeural

FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",          # macOS
    "/Library/Fonts/Arial Unicode.ttf",                       # macOS
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",        # Linux
    "C:/Windows/Fonts/arial.ttf",                             # Windows
]
FONT_BOLD_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
SR = 24000  # частота дискретизации


def find_font(cands):
    for p in cands:
        if os.path.exists(p):
            return p
    sys.exit("Не найден шрифт с кириллицей. Укажи путь в FONT_CANDIDATES.")


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("Ошибка ffmpeg:\n" + r.stderr[-2000:])


def duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True).stdout.strip()
    return float(out)


def wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def draw_frame(path, num, total, ru, sk, font_reg, font_bold):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    f_num = ImageFont.truetype(font_reg, 28)
    f_ru = ImageFont.truetype(font_reg, 54)
    f_sk = ImageFont.truetype(font_bold, 64)
    d.text((40, 30), f"{num} / {total}", font=f_num, fill=NUM_COLOR)

    blocks = [(wrap(d, ru, f_ru, W - 160), f_ru, RU_COLOR, 70)]
    if sk:
        blocks.append((wrap(d, sk, f_sk, W - 160), f_sk, SK_COLOR, 82))
    gap = 60
    total_h = sum(len(l) * lh for l, _, _, lh in blocks) + gap * (len(blocks) - 1)
    y = (H - total_h) // 2
    for lines, font, color, lh in blocks:
        for line in lines:
            w = d.textlength(line, font=font)
            d.text(((W - w) / 2, y), line, font=font, fill=color)
            y += lh
        y += gap
    img.save(path)


async def tts(text, voice, out_mp3):
    import edge_tts
    for attempt in range(3):
        try:
            await edge_tts.Communicate(text, voice).save(out_mp3)
            return
        except Exception as e:
            if attempt == 2:
                raise
            await asyncio.sleep(2)


def fake_tts(text, out_mp3):
    # для проверки без интернета: тон длиной ~ по числу символов
    dur = max(1.0, len(text) * 0.07)
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=f=440:d={dur}", out_mp3])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("phrases")
    ap.add_argument("output", nargs="?", default="trener.mp4")
    ap.add_argument("--pause", type=float, default=4.0, help="секунд на ответ")
    ap.add_argument("--repeat", type=int, default=2, help="сколько раз звучит словацкая фраза")
    ap.add_argument("--sk-voice", default=SK_VOICE)
    ap.add_argument("--ru-voice", default=RU_VOICE)
    ap.add_argument("--fake", action="store_true", help="без интернета, тон вместо голоса")
    a = ap.parse_args()

    if not shutil.which("ffmpeg"):
        sys.exit("Нужен ffmpeg: brew install ffmpeg")

    pairs = []
    with open(a.phrases, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" not in line:
                print("Пропускаю (нет |):", line)
                continue
            ru, sk = [p.strip() for p in line.split("|", 1)]
            pairs.append((ru, sk))
    if not pairs:
        sys.exit("В файле нет пар фраз.")

    font_reg = find_font(FONT_CANDIDATES)
    font_bold = find_font(FONT_BOLD_CANDIDATES + FONT_CANDIDATES)
    tmp = tempfile.mkdtemp(prefix="trener_")
    seg_list = []

    for i, (ru, sk) in enumerate(pairs, 1):
        print(f"[{i}/{len(pairs)}] {sk}")
        ru_mp3, sk_mp3 = f"{tmp}/ru{i}.mp3", f"{tmp}/sk{i}.mp3"
        if a.fake:
            fake_tts(ru, ru_mp3)
            fake_tts(sk, sk_mp3)
        else:
            asyncio.run(tts(ru, a.ru_voice, ru_mp3))
            asyncio.run(tts(sk, a.sk_voice, sk_mp3))

        imgA, imgB = f"{tmp}/a{i}.png", f"{tmp}/b{i}.png"
        draw_frame(imgA, i, len(pairs), ru, None, font_reg, font_bold)
        draw_frame(imgB, i, len(pairs), ru, sk, font_reg, font_bold)

        d_ru = duration(ru_mp3)
        lead, between, tail = 0.4, 0.9, 1.2
        dur_a = lead + d_ru + a.pause

        # звук: тишина, рус, пауза на ответ, словацкая x N, хвост
        audio_inputs = []
        audio_inputs += ["-f", "lavfi", "-t", f"{lead}", "-i", f"anullsrc=r={SR}:cl=mono"]
        audio_inputs += ["-i", ru_mp3]
        audio_inputs += ["-f", "lavfi", "-t", f"{a.pause}", "-i", f"anullsrc=r={SR}:cl=mono"]
        n = 3
        for r in range(a.repeat):
            audio_inputs += ["-i", sk_mp3]
            n += 1
            if r < a.repeat - 1:
                audio_inputs += ["-f", "lavfi", "-t", f"{between}", "-i", f"anullsrc=r={SR}:cl=mono"]
                n += 1
        audio_inputs += ["-f", "lavfi", "-t", f"{tail}", "-i", f"anullsrc=r={SR}:cl=mono"]
        n += 1
        norm = "".join(f"[{k}:a]aresample={SR},aformat=channel_layouts=mono[x{k}];" for k in range(n))
        concat = "".join(f"[x{k}]" for k in range(n)) + f"concat=n={n}:v=0:a=1[aout]"
        seg_wav = f"{tmp}/seg{i}.wav"
        run(["ffmpeg", "-y", *audio_inputs, "-filter_complex", norm + concat,
             "-map", "[aout]", seg_wav])

        # видео-сегмент: картинка A, потом B
        seg_mp4 = f"{tmp}/seg{i}.mp4"
        total = duration(seg_wav)
        dur_b = total - dur_a
        run(["ffmpeg", "-y",
             "-loop", "1", "-t", f"{dur_a:.3f}", "-i", imgA,
             "-loop", "1", "-t", f"{dur_b:.3f}", "-i", imgB,
             "-i", seg_wav,
             "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0,fps=25,format=yuv420p[v]",
             "-map", "[v]", "-map", "2:a",
             "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
             "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-shortest", seg_mp4])
        seg_list.append(seg_mp4)

    lst = f"{tmp}/list.txt"
    with open(lst, "w") as f:
        for s in seg_list:
            f.write(f"file '{s}'\n")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy",
         "-movflags", "+faststart", a.output])
    shutil.rmtree(tmp, ignore_errors=True)
    print("Готово:", os.path.abspath(a.output))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Сценки «Словацкий на слух»: scene_N/scene_N.txt -> scene_N.mp4 + обложка + описание.

Отдельная серия, не уроки: тренируем ПОНИМАНИЕ (словацкий -> русский), а не говорение.
  1. Слушаем целиком: весь диалог двумя голосами, на экране только кто говорит.
  2. Разбираем по репликам: словацкий (текст на экране) -> пауза -> русский перевод -> словацкий ещё раз.
  3. Ещё раз целиком: диалог со словацким текстом на экране.

Озвучка, кадры, проверка ударений и сборка видео — общие с make_lesson.py
(тот же кэш .tts_cache, те же stress_ok.txt / stress_ipa.txt).
Запуск: source .venv/bin/activate && python3 make_scene.py scene_1/scene_1.txt   (--fake — без интернета)
"""
import argparse
import os
import re
import shutil
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

import make_lesson as L

SCENE_VOICES = {"R": L.SK_VOICE, "H": "sk-SK-LukasNeural"}
ROLE_COLORS = [(238, 28, 37), (11, 78, 162), (20, 130, 70)]   # роли по порядку появления: красная, синяя, зелёная
THINK_MIN, THINK_MAX = 2.0, 4.5      # пауза «что это значит?» после словацкой реплики
HASHTAGS = L.HASHTAGS + " #словацкийнаслух #диалогнасловацком"

NARRATION = {
    # Настя (7.12.2026): диктор коротко, без повторов; как устроена сценка, не объяснять
    "listen": "Послушайте весь разговор. Не страшно, если поймёте не всё.",
    "each": "Теперь по одной фразе. Попробуйте понять сами, потом услышите перевод.",
    "again": "И ещё раз весь разговор.",
    "end": "Сценка окончена. До встречи!",
}
CHAPTERS = {"listen": "Слушаем целиком", "each": "Разбираем по репликам", "again": "Ещё раз целиком"}


def parse_scene(path):
    meta, lines = {}, []
    in_scene = False
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line == "[scene]":
                in_scene = True
                continue
            if not in_scene:
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
                continue
            m = re.fullmatch(r"(\w+):\s*(.+?)\s*\|\s*(.+)", line)
            if not m:
                print("Пропускаю строку (нужно «РОЛЬ: словацкий | русский»):", line)
                continue
            lines.append((m.group(1), m.group(2), m.group(3)))
    return meta, lines


class ScenePainter(L.Painter):
    """Кадр сценки: сверху красным — кто говорит, ниже словацкий и (если нужно) русский."""

    def scene_frame(self, role, sk=None, ru=None, hide_ru=False, color=ROLE_COLORS[0]):
        sk, ru = L.shown(sk), L.shown(ru)
        key = ("scene", role, sk, ru, hide_ru, color)
        if key in self.cache:
            return self.cache[key]
        img = Image.new("RGB", (L.W, L.H), L.BG)
        d = ImageDraw.Draw(img)
        max_w = L.W - 240
        f_role = ImageFont.truetype(self.bold, 64 if sk else 96)
        if not sk:                                   # слушаем целиком: только кто говорит
            w = d.textlength(role, font=f_role)
            d.text(((L.W - w) / 2, (L.H - 96) / 2), role, font=f_role, fill=color)
            return self._save(img, key)
        f_sk, l_sk, s_sk = self._fit(sk, self.bold, 110, 56, max_w, 4)
        f_ru, l_ru, s_ru = self._fit(ru or "", self.reg, 72, 42, max_w, 4)
        lh_sk, lh_ru = int(s_sk * 1.2), int(s_ru * 1.25)
        n_ru = len(l_ru) if ru else 0
        total = 64 + 70 + lh_sk * len(l_sk) + (80 + lh_ru * n_ru if n_ru else 0)
        y = max(60, (L.H - total) // 2)
        w = d.textlength(role, font=f_role)
        d.text(((L.W - w) / 2, y), role, font=f_role, fill=color)
        y += 64 + 70
        for line in l_sk:
            w = d.textlength(line, font=f_sk)
            d.text(((L.W - w) / 2, y), line, font=f_sk, fill=L.SK_COLOR)
            y += lh_sk
        if n_ru and not hide_ru:
            y += 80
            for line in l_ru:
                w = d.textlength(line, font=f_ru)
                d.text(((L.W - w) / 2, y), line, font=f_ru, fill=L.RU_COLOR)
                y += lh_ru
        return self._save(img, key)


def build(meta, lines, tts, painter):
    tl = L.Timeline()
    num, title = meta.get("number", ""), meta.get("title", "")
    voices = {r: meta.get(f"voice_{r}", SCENE_VOICES.get(r, L.SK_VOICE)) for r, _, _ in lines}
    role = lambda r: meta.get(f"role_{r}", r)
    order = list(dict.fromkeys(r for r, _, _ in lines))
    col = lambda r: ROLE_COLORS[order.index(r) % len(ROLE_COLORS)]

    def narrate(key, card, sub=None):
        if key in CHAPTERS:
            tl.chapters.append((tl.t, CHAPTERS[key]))
        tl.show(painter.frame(title=card, subtitle=sub))
        tl.pause(0.5)
        tl.say(tts.get(NARRATION[key], L.NARRATOR_VOICE))
        tl.pause(1.0)

    tl.show(painter.frame(title=f"Сценка {num}", subtitle=title))
    tl.pause(0.6)
    tl.say(tts.get(meta.get("intro", f"Сценка: {title}."), L.NARRATOR_VOICE))
    tl.pause(1.2)

    # 1. целиком, без текста
    narrate("listen", "Слушаем целиком", "постарайтесь понять, о чём разговор")
    for r, sk, _ in lines:
        tl.show(painter.scene_frame(role(r), color=col(r)))
        tl.say(tts.get(sk, voices[r]))
        tl.pause(0.45)
    tl.pause(1.0)

    # 2. по репликам
    narrate("each", "Разбираем по репликам", "что это значит?")
    for r, sk, ru in lines:
        tl.show(painter.scene_frame(role(r), sk, ru, hide_ru=True, color=col(r)))
        sk_wav = tts.get(sk, voices[r])
        tl.say(sk_wav)
        tl.pause(max(THINK_MIN, min(THINK_MAX, 1.0 + 0.5 * L.wav_seconds(sk_wav))))
        tl.show(painter.scene_frame(role(r), sk, ru, color=col(r)))
        tl.say(tts.get(ru, L.RU_VOICE))
        tl.pause(0.7)
        tl.say(sk_wav)
        tl.pause(1.3)

    # 3. ещё раз целиком, со словацким текстом
    narrate("again", "Ещё раз целиком", "теперь всё понятно")
    for r, sk, _ in lines:
        tl.show(painter.scene_frame(role(r), sk, color=col(r)))
        tl.say(tts.get(sk, voices[r]))
        tl.pause(0.45)
    tl.pause(1.0)

    tl.show(painter.frame(title="Сценка окончена", subtitle=f"Сценка {num}"))
    tl.pause(0.5)
    tl.say(tts.get(NARRATION["end"], L.NARRATOR_VOICE))
    tl.pause(2.0)
    return tl


def check_stress(project, meta, lines):
    ok, homo = L.load_stress_ok(project)
    ipa = L.load_stress_ipa(project)
    avoid = {w for w, v in ipa.items() if v == "-"}
    texts = list(NARRATION.values()) + [meta.get("intro", "")] + [ru for _, _, ru in lines]
    found = {w: t for t in texts for w in L.risky_in(t, avoid)}
    if found:
        print("\nСТОП: в сценке есть слова, которые голос не умеет произносить правильно:")
        for w, t in sorted(found.items()):
            print(f"  {w:<20} — «{t}»")
        sys.exit("Перефразируй без них (список — stress_ipa.txt, строки «слово -»).")
    bad = L.unchecked_stress(texts, ok | homo | set(ipa) | set(L.ACCENTS), set())
    if bad:
        print("\nСТОП: в русском тексте есть слова с непроверенным ударением:")
        for w, t in sorted(bad.items()):
            print(f"  {w:<20} — «{t}»")
        sys.exit("Однозначное — в stress_ok.txt; два ударения по смыслу — «!слово»; "
                 "голос не умеет — stress_ipa.txt.")


def write_description(meta, lines, tl, path):
    num, title = meta.get("number", ""), meta.get("title", "")
    out = [f"Словацкий на слух. Сценка {num}. {title}", ""]
    if meta.get("desc"):
        out += [meta["desc"], ""]
    out += L.PLAYLIST_LINKS + [""]
    out += ["Серия «Словацкий на слух» — к тренажёру словацкого языка (уроки 136+). "
            "Здесь учимся понимать, что говорят словаки: сначала слушаем диалог целиком, "
            "потом каждую реплику с переводом, в конце — ещё раз.", ""]
    chapters = [(0.0 if i == 0 else t, n) for i, (t, n) in enumerate(tl.chapters)]
    out += ["Таймкоды:"] + [f"{L.fmt_time(t)} {n}" for t, n in chapters] + [""]
    out += ["Диалог:"]
    for r, sk, ru in lines:
        out.append(f"— {L.shown(sk)} ({L.shown(ru)})")
    out += ["", HASHTAGS]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def write_thumbnail(meta, path):
    parts = [p.strip() for p in (meta.get("thumb") or meta.get("title", "")).split("|") if p.strip()]
    tw, th = 1280, 720
    img = Image.new("RGB", (tw, th), "white")
    d = ImageDraw.Draw(img)
    for i, c in enumerate([(255, 255, 255), (11, 78, 162), (238, 28, 37)]):
        d.rectangle([0, i * th // 3, 34, (i + 1) * th // 3], fill=c)
    d.rectangle([0, 0, 34, th // 3], outline=(220, 220, 220))
    bold = L.find_font(L.FONT_BOLD)
    x = 90
    d.text((x, 60), "СЛОВАЦКИЙ НА СЛУХ", font=ImageFont.truetype(bold, 44), fill=(150, 150, 150))
    d.text((x, 120), f"Сценка {meta.get('number', '')}", font=ImageFont.truetype(bold, 150),
           fill=(11, 78, 162))
    y = 330
    for ln in parts[:2]:
        size = 96
        while size > 40 and d.textlength(ln, font=ImageFont.truetype(bold, size)) > tw - x - 60:
            size -= 4
        d.text((x, y), ln, font=ImageFont.truetype(bold, size), fill="black")
        y += int(size * 1.22)
    img.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scene")
    ap.add_argument("output", nargs="?")
    ap.add_argument("--fake", action="store_true", help="без интернета, тоны вместо голоса")
    a = ap.parse_args()
    if not shutil.which("ffmpeg"):
        sys.exit("Нужен ffmpeg: brew install ffmpeg")

    meta, lines = parse_scene(a.scene)
    if not lines:
        sys.exit("В файле нет реплик (секция [scene]).")
    num = meta.get("number") or re.sub(r"\D", "", os.path.basename(a.scene)) or "x"
    project = os.path.dirname(os.path.abspath(__file__))
    scene_dir = os.path.dirname(os.path.abspath(a.scene))
    out = a.output or os.path.join(scene_dir, f"scene_{num}.mp4")
    check_stress(project, meta, lines)

    tmp = tempfile.mkdtemp(prefix="scene_")
    try:
        env = L.load_env(project)
        tts = L.TTS(os.path.join(project, ".tts_cache" + ("_fake" if a.fake else "")), a.fake,
                    azure_key=env.get("AZURE_SPEECH_KEY", ""),
                    azure_region=env.get("AZURE_SPEECH_REGION", "northeurope"))
        tts.risky_words = L.risky_words(project)
        tts.ipa = L.load_stress_ipa(project)
        tts.narration_ok = {L.speakable(v) for v in NARRATION.values()}
        print(f"Озвучка: {tts.engine}. Озвучиваю и рисую кадры…")
        tl = build(meta, lines, tts, ScenePainter(tmp))
        print("Собираю видео…")
        total = L.render(tl, out, tmp)
        L.mark_fake(out, a.fake)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out_dir = os.path.dirname(os.path.abspath(out))
    desc = os.path.join(out_dir, f"description_scene_{num}.txt")
    thumb = os.path.join(out_dir, f"thumb_scene_{num}.png")
    write_description(meta, lines, tl, desc)
    write_thumbnail(meta, thumb)
    check = L.write_stress_check(tts, os.path.join(out_dir, f"stress_check_scene_{num}"))
    print(f"Готово: {os.path.abspath(out)}  ({int(total // 60)} мин {int(total % 60)} с)")
    print(f"Описание для YouTube: {desc}")
    print(f"Обложка: {thumb}")
    if check:
        print(f"Проверка ударений на слух: {check}  ({len(tts.stressed)} фраз)")


if __name__ == "__main__":
    main()

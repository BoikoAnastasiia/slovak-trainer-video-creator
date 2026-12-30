#!/usr/bin/env python3
"""
Видео-урок по словацкому в стиле ddPoliglot.

  python3 make_lesson.py lesson_136.txt              -> lesson_136.mp4
  python3 make_lesson.py lesson_136.txt --seed 7     -> другой порядок в части 4

Части урока:
  1. Повторяем прошлый урок      словацкий -> пауза -> русский
  2. Новые слова и фразы          сначала все подряд, потом: словацкий -> русский -> словацкий медленно
  3. Короткие слова               русский -> пауза -> словацкий
  4. Говорим                      русский -> пауза -> словацкий, всё перемешано с повторами;
                                  ~35 % — старое из прошлых уроков (OLD_SHARE)
"""
import argparse
import array
import asyncio
import difflib
import hashlib
import os
import random
import re
import shutil
import subprocess
import unicodedata
import sys
import tempfile
import time
import wave

from PIL import Image, ImageDraw, ImageFont

# ---------------- настройки ----------------
W, H = 1920, 1080
FPS = 25
BG = (255, 255, 255)
SK_COLOR = (0, 0, 0)
RU_COLOR = (165, 165, 165)
TITLE_COLOR = (0, 0, 0)

RU_VOICE = "ru-RU-SvetlanaNeural"      # русские переводы фраз
NARRATOR_VOICE = "ru-RU-DmitryNeural"  # мужской голос диктора: объявления частей урока
SK_VOICE = "sk-SK-ViktoriaNeural"      # мужской: sk-SK-LukasNeural
SLOW_RATE = "-35%"

REPS = {"new": 5, "new_words": 3, "phrases": 5, "words": 3, "old": 1}
# Доля старого материала в части 4 (по числу повторов). 0.35 = 35 % старого, 65 % нового.
# Скрипт сам добирает недостающее случайными словами и фразами из прошлых уроков
# (из [new_words], [new], [words], [phrases], [old]). Каждый раз — свой набор.
# В файле урока можно поменять: old_share: 0.25  (0 — не добирать).
OLD_SHARE = 0.35
# Уроки серии «Падежи», где есть одиночные слова в падеже без предлога (ujovi, žehličku).
# Настя (4.12.2026): так падеж не слышен по-русски — такие слова в старое не брать.
BARE_CASE_LESSONS = {171, 172}
LESSONS_DIR = "lessons"   # все уроки лежат в lessons/lesson_N/ (с 5.12.2026)
# new_words — новые отдельные слова: показываются в части 2, в части 4 по 3 раза
MIN_GAP = 7          # одна и та же фраза не чаще, чем через столько шагов
SHORT_MAX_WORDS = 2  # до скольких слов считается «словом», а не фразой
MAX_LONG_RUN = 1     # сколько длинных фраз подряд можно, потом обязательно слово

# Пауза на ответ (русский -> ПАУЗА -> словацкий) считается по длине словацкой озвучки:
#   PAUSE_BASE + PAUSE_FACTOR * (сколько секунд звучит правильный ответ),
#   но не меньше PAUSE_MIN и не больше PAUSE_MAX.
#   «okno» ~1.8 с, «Kde je kabínka?» ~2.5 с, длинное предложение ~5–6.5 с.
#   Нужно больше времени — увеличь PAUSE_FACTOR (например, 1.8); меньше — уменьши.
PAUSE_BASE = 1.0
PAUSE_FACTOR = 1.5
PAUSE_MIN = 1.5
PAUSE_MAX = 6.5
GAP_AFTER = 0.7      # пауза в частях «просто послушайте», где повторять вслух не просят

# Пауза на повторение: после словацкого должно хватить времени повторить вслух или про себя.
# Считается от реальной длины речи (в файлах озвучки в конце уже есть своя тишина ~0,8–1,3 с,
# она засчитывается): REPEAT_BASE + REPEAT_FACTOR * (секунды речи), от REPEAT_MIN до REPEAT_MAX.
REPEAT_BASE = 1.2
REPEAT_FACTOR = 1.0
REPEAT_MIN = 2.2
REPEAT_MAX = 7.0

CHAPTERS = {
    "review": "Вспоминаем прошлый урок",
    "new_all": "Новые слова и фразы",
    "short": "Повторяем слова прошлых уроков",
    "speak": "Тренируем память",
}

# Ссылки на плейлисты и сайт Kamzík — в КАЖДОМ описании (уроки и сценки), сразу после описания темы
PLAYLIST_LINKS = [
    "🎧 Все уроки тренажёра по порядку: https://www.youtube.com/playlist?list=PLTGj_Gtnsr5U",
    "💬 Словацкий на слух, живые диалоги: https://www.youtube.com/playlist?list=PLYj9L9A_aaUo",
    "✍️ Kamzík, грамматика и правописание в коротких упражнениях: https://kamzik.azurewebsites.net",
]

HASHTAGS = "#словацкийязык #учимсловацкий #slovenčina #словацкий #slovak #learnslovak #тренажерсловацкого"

# Что говорит диктор (мужской голос). «´» после гласной — ударение для озвучки.
# Любую реплику можно заменить в файле урока строкой say_КЛЮЧ: текст
# (например, say_review: Давайте вспомним, что мы выучили на прошлых уроках.)
# Проще: review_topic: уроке про одежду  ->  «Давайте вспомним, что мы выучили на уроке про одежду.»
NARRATION = {
    "review": "Давайте вспомним, что мы выучили на прошлом уроке. Просто послушайте.",
    "new_all": "Учим новые слова́ и фразы. Сейчас я просто прочитаю новые слова́ и фразы этого урока. Просто послушайте их.",
    "new_each": "Теперь изучаем новые слова́ и фразы. Постарайтесь произнести новое слово или фразу и запомнить, что оно означает.",
    "short": "Давайте повторим слова́ из прошлых уроков. Услышите слово на русском — постарайтесь вспомнить его перевод на словацкий.",
    "speak": "Тренируем память. Давайте закрепим новые и старые слова́ и фразы. После того как услышите слово или фразу на русском, постарайтесь перевести и произнести её вслух. Это будет тренировать ваше произношение и память.",
    "end": "Урок окончен. До встречи!",
}

# Урок-повторение по теме (строка `theme_review: yes` в файле урока): слова не новые, а собраны
# из прошлых уроков. Диктор, заставки и описание говорят «по теме», а не «новые».
# `links: 137, 147, 159` — в описание попадут ссылки на эти уроки (адреса — youtube_links.csv).
THEME_CHAPTER = "Слова и фразы по теме"
THEME_NARRATION = {
    "new_all": "Вспоминаем слова́ и фразы по теме. Сейчас я просто прочитаю их подряд. Просто послушайте.",
    "new_each": "Теперь повторяем каждое слово и каждую фразу. Произносите вслух и вспоминайте, что это означает.",
    "short": "Давайте повторим слова́ по теме. Услышите слово на русском — постарайтесь вспомнить его перевод на словацкий.",
    "speak": "Тренируем память. После того как услышите слово или фразу на русском, постарайтесь перевести и произнести её вслух.",
}
LINKS_FILE = "youtube_links.csv"     # номер урока,код видео

FONT_BOLD = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
FONT_REG = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
]
SR = 24000


# ---------------- утилиты ----------------
def find_font(cands):
    for p in cands:
        if os.path.exists(p):
            return p
    sys.exit("Не найден шрифт с кириллицей — поправь FONT_BOLD / FONT_REG в скрипте.")


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("Ошибка ffmpeg:\n" + r.stderr[-2000:])


# {на экране=как читать}: «Stojí to {180=stoosemdesiat} eur.» — на экране 180, голос читает словами.
# Так числа всегда звучат в правильной форме (zo štyroch tisíc, v roku tisíc deväťsto…).
SAY_RE = re.compile(r"\{([^{}=]*)=([^{}]*)\}")

# Ударения для русских голосов: знак ´ (U+0301) ставится сразу после гласной.
# Слова из этого словаря исправляются автоматически во всех русских фразах.
# Если в конкретной фразе нужно другое ударение, напиши его прямо в тексте
# («Какого числа́?», «Он стои́т»): слово со знаком словарь не трогает.
# На экране и в описании знак не показывается.
ACUTE = "́"
ACCENTS = {
    "стоит": "сто́ит",
    "числа": "чи́сла",
    "плачу": "плачу́",
    "заплачу": "заплачу́",
    "хлопок": "хло́пок",
    "хлопковый": "хло́пковый",
    "хлопковые": "хло́пковые",
    "дома": "до́ма",            # «дома́» (мн. ч. от дом) — пиши знак в тексте
    "дела": "дела́",            # «Как дела?»
    "почту": "по́чту",
    "руки": "ру́ки",
    "яйца": "я́йца",            # «два яйца́» — пиши знак в тексте
    "года": "го́да",            # «два го́да»; «года́» (мн. ч.) — знак в тексте
    "велико": "велико́",
    "малы": "малы́",
    "кошице": "ко́шице",
    "занятость": "за́нятость",
    "распишитесь": "распиши́тесь",
    "договор": "догово́р",
    "еще": "ещё",
}
ACCENT_RE = re.compile(
    r"(?<![а-яё́])(" + "|".join(ACCENTS) + r")(?![а-яё́])", re.IGNORECASE)

# Проверка ударений перед сборкой. Каждое русское слово, которое читает голос, должно быть
# или в списке проверенных (stress_ok.txt рядом со скриптом), или в ACCENTS, или со знаком ´
# прямо в тексте. Иначе сборка останавливается и печатает непроверенные слова.
# Слова со строкой «!слово» в stress_ok.txt — с двумя возможными ударениями
# (спу́ститесь/спусти́тесь): знак для них надо ставить в каждой фразе.
STRESS_OK_FILE = "stress_ok.txt"
VOWELS = set("аеёиоуыэюя")


IPA_MARK_RE = "\x01([^\x02]+)\x02([^\x03]+)\x03"


def mark_ipa(text, ipa):
    """Слова из stress_ipa.txt помечаются для <phoneme> (ударение по фонетической записи).
    Нужна запись со слогами через точку и ˈ перед ударным слогом: zə.plɐ.ˈt͡ɕu"""
    def fix(m):
        ph = ipa.get(m.group(0).lower())
        return f"\x01{m.group(0)}\x02{ph}\x03" if ph and ph != "-" else m.group(0)
    return re.sub(r"[а-яёА-ЯЁ]+", fix, text)


def accented(text):
    """Расставляет ударения из словаря ACCENTS, сохраняя заглавную букву."""
    def fix(m):
        word = ACCENTS[m.group(1).lower()]
        return word.capitalize() if m.group(1)[0].isupper() else word
    return ACCENT_RE.sub(fix, text)


def shown(text):
    """То, что видно на экране: из {180=stoosemdesiat} остаётся 180, знаки ударения убираются."""
    if not text:
        return text
    return SAY_RE.sub(lambda m: m.group(1).strip(), text).replace(ACUTE, "")


def speakable(text):
    """Что читает голос: числа словами, пояснения в скобках убираем."""
    text = SAY_RE.sub(lambda m: m.group(2).strip(), text)
    return re.sub(r"\s*\([^)]*\)", "", text).strip()


def norm(text):
    return re.sub(r"[^\w]+", " ", speakable(text).replace(ACUTE, "").lower()).strip()


def load_stress_ok(project):
    ok, homo = set(), set()
    path = os.path.join(project, STRESS_OK_FILE)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                w = line.split("#", 1)[0].strip().lower()
                if w.startswith("!"):
                    homo.add(w[1:].strip())
                elif w:
                    ok.update(w.split())
    return ok, homo


def spoken_russian(meta, sec, past=()):
    """Все русские тексты, которые прочитает голос в этом уроке (включая возможное старое)."""
    texts = [meta.get(f"say_{k}", v) for k, v in NARRATION.items()]
    if meta.get("review_topic"):
        texts.append(f"Давайте вспомним, что мы выучили на {meta['review_topic']}.")
    texts.append(meta.get("intro", "Тема урока — " + meta.get("title", "")))
    texts += [v for k, v in meta.items() if k.startswith("say_")]
    texts += [ru for items in sec.values() for _, ru in items if ru]
    texts += [ru for _, ru in past if ru]
    return texts


def unchecked_stress(texts, ok, homo):
    """{слово: пример фразы} для слов, ударение в которых никто не проверил."""
    bad = {}
    for t in texts:
        said = accented(speakable(t))
        for w in re.findall(r"[а-яёА-ЯЁ́]+", said):
            lw = w.lower()
            if ACUTE in lw or "ё" in lw or sum(c in VOWELS for c in lw) < 2:
                continue
            if lw in homo or lw not in ok:
                bad.setdefault(lw, said)
    return bad


STRESS_IPA_FILE = "stress_ipa.txt"


def load_stress_ipa(project):
    """stress_ipa.txt: «слово ipa» — голос читает слово по фонетической записи (проверено на слух);
    «слово -» — голос не умеет это слово ни так, ни так: в уроке его быть не должно."""
    ipa = {}
    path = os.path.join(project, STRESS_IPA_FILE)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                parts = line.split("#", 1)[0].split()
                if len(parts) >= 2:
                    ipa[parts[0].lower()] = parts[1]
    return ipa


def risky_words(project):
    """Спорные для голоса слова: ACCENTS, «!» из stress_ok.txt и всё из stress_ipa.txt.
    Фразы с ними попадают в stress_check — послушать до загрузки."""
    _, homo = load_stress_ok(project)
    return set(ACCENTS) | homo | set(load_stress_ipa(project))


def risky_in(text, risky):
    words = re.findall(r"[а-яё]+", speakable(text).replace(ACUTE, "").lower())
    return sorted({w for w in words if w in risky})


def check_stress(project, meta, sec, past):
    ok, homo = load_stress_ok(project)
    ipa = load_stress_ipa(project)
    avoid = {w for w, v in ipa.items() if v == "-"}
    own = [t for t in spoken_russian(meta, sec) if t not in NARRATION.values()]
    found = {}
    for t in own:
        for w in risky_in(t, avoid):
            found.setdefault(w, t)
    if found:
        print("\nСТОП: в уроке есть слова, которые голос не умеет произносить правильно:")
        for w, example in sorted(found.items()):
            print(f"  {w:<20} — «{example}»")
        sys.exit("Перефразируй без них (список — stress_ipa.txt, строки «слово -»).")
    known = ok | homo | set(ipa) | set(ACCENTS)
    bad = unchecked_stress(spoken_russian(meta, sec, past), known, set())
    if not bad:
        return
    print("\nСТОП: в русском тексте есть слова с непроверенным ударением:")
    for w, example in sorted(bad.items()):
        print(f"  {w:<20} — «{example}»")
    sys.exit("Проверь каждое: однозначное — допиши в stress_ok.txt; два ударения по смыслу — "
             "«!слово» в stress_ok.txt (фразы с ним попадут в stress_check); голос не умеет — "
             "stress_ipa.txt.")


def collect_past(project, num):
    """Все слова и фразы из уроков с меньшим номером (без повторов)."""
    try:
        num = int(num)
    except ValueError:
        return []
    out, seen = [], set()
    root = os.path.join(project, LESSONS_DIR)
    for name in sorted(os.listdir(root)):
        m = re.fullmatch(r"lesson_(\d+)", name)
        if not m or int(m.group(1)) >= num:
            continue
        path = os.path.join(root, name, f"{name}.txt")
        if not os.path.exists(path):
            continue
        _, s = parse_lesson(path)
        for sect in ("new_words", "new", "words", "phrases", "old"):
            for sk, ru in s.get(sect, []):
                k = norm(sk)
                # одиночная форма в падеже (žehličku | утюг): по-русски падеж не слышен — в старое не берём
                if int(m.group(1)) in BARE_CASE_LESSONS and " " not in sk.strip():
                    continue
                if ru and k not in seen:
                    seen.add(k)
                    out.append((sk, ru))
    return out


def parse_lesson(path):
    meta, sec, cur = {}, {}, None
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            m = re.fullmatch(r"\[(\w+)\]", line)
            if m:
                cur = m.group(1)
                sec.setdefault(cur, [])
                continue
            if cur is None and ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
                continue
            if "|" not in line:
                if cur == "review":          # в повторении перевод не нужен
                    sec[cur].append((line, ""))
                    continue
                print("Пропускаю строку без |:", line)
                continue
            sk, ru = [p.strip() for p in line.split("|", 1)]
            sec[cur].append((sk, ru))
    return meta, sec


# ---------------- озвучка с кэшем ----------------
def load_env(folder):
    """Читает .env (главный) и azure.conf (запасной) рядом со скриптом.
    Строки вида KEY=value; непустое значение из .env важнее."""
    env = {}
    for name in ("azure.conf", ".env"):
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("export "):
                    line = line[7:]
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    v = v.strip().strip('"').strip("'")
                    if v:
                        env[k.strip()] = v
    # поддержка и других привычных имён переменных
    env.setdefault("AZURE_SPEECH_KEY", env.get("SPEECH_KEY", env.get("AZURE_KEY", "")))
    env.setdefault("AZURE_SPEECH_REGION", env.get("SPEECH_REGION", env.get("AZURE_REGION", "northeurope")))
    return env


class TTS:
    def __init__(self, cache_dir, fake=False, azure_key="", azure_region=""):
        self.dir = cache_dir
        self.fake = fake
        self.azure_key = azure_key
        self.azure_region = azure_region
        self.stressed = {}      # русские фразы со спорными словами -> их звук (для файла проверки)
        self.risky_words = set()
        self.narration_ok = {speakable(v) for v in NARRATION.values()}   # реплики, проверенные на слух
        self.ipa = {}           # слово -> фонетическая запись (stress_ipa.txt)
        os.makedirs(cache_dir, exist_ok=True)

    @property
    def engine(self):
        if self.fake:
            return "тестовые тоны"
        return "Azure" if self.azure_key else "edge-tts"

    def _azure(self, text, voice, rate, out_wav):
        import urllib.request
        import urllib.error
        import http.client
        from xml.sax.saxutils import escape
        lang = voice[:5]
        body = re.sub(IPA_MARK_RE, lambda m: f'<phoneme alphabet="ipa" ph="{m.group(2)}">'
                      f'{m.group(1)}</phoneme>', escape(text))
        ssml = (f'<speak version="1.0" xml:lang="{lang}" '
                f'xmlns="http://www.w3.org/2001/10/synthesis">'
                f'<voice name="{voice}"><prosody rate="{rate}">{body}'
                f'</prosody></voice></speak>')
        url = f"https://{self.azure_region}.tts.speech.microsoft.com/cognitiveservices/v1"
        for attempt in range(6):
            req = urllib.request.Request(url, data=ssml.encode("utf-8"), method="POST", headers={
                "Ocp-Apim-Subscription-Key": self.azure_key,
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm",
                "User-Agent": "slovak-trainer",
            })
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = resp.read()
                with open(out_wav, "wb") as f:
                    f.write(data)
                return
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    sys.exit("Azure не принял ключ (401). Проверь AZURE_SPEECH_KEY и регион в .env")
                if e.code in (429, 500, 502, 503) and attempt < 5:
                    time.sleep(3 + attempt * 4)      # бесплатный уровень ограничивает частоту
                    continue
                raise
            except (urllib.error.URLError, http.client.HTTPException, OSError):
                # обрыв связи посреди ответа (IncompleteRead), таймаут и т.п. — пробуем ещё раз
                if attempt < 5:
                    time.sleep(3 + attempt * 2)
                    continue
                raise

    def get(self, text, voice, rate="+0%"):
        wav = self._get(text, voice, rate)
        if voice == NARRATOR_VOICE and speakable(text) not in self.narration_ok:
            # вступление и другие нестандартные реплики диктора — всегда в проверку (урок 198: «сло́ва»)
            self.stressed.setdefault(speakable(text).replace(ACUTE, ""), wav)
        elif voice.startswith("ru") and voice != NARRATOR_VOICE and self.risky_words:
            said = speakable(text).replace(ACUTE, "")
            if risky_in(said, self.risky_words):
                self.stressed.setdefault(said, wav)
        return wav

    def _get(self, text, voice, rate="+0%"):
        text = speakable(text)
        if voice == NARRATOR_VOICE and text in {speakable(v) for v in NARRATION.values()}:
            text = accented(text)          # стандартные реплики диктора проверены на слух — как были
        elif voice.startswith("ru"):
            text = text.replace(ACUTE, "")  # знак ´ Azure портит («до́ма» -> «дАма»), не передаём
            if self.ipa and self.azure_key and not self.fake:
                text = mark_ipa(text, self.ipa)
        key = hashlib.md5(f"{voice}|{rate}|{text}".encode()).hexdigest()
        wav = os.path.join(self.dir, key + ".wav")
        if os.path.exists(wav):
            return wav
        if self.azure_key and not self.fake:
            tmp = wav + ".part"
            self._azure(text, voice, rate, tmp)
            run(["ffmpeg", "-y", "-i", tmp, "-ar", str(SR), "-ac", "1",
                 "-sample_fmt", "s16", "-f", "wav", wav])
            os.remove(tmp)
            return wav
        mp3 = os.path.join(self.dir, key + ".mp3")
        if self.fake:
            slow = 1.5 if rate.startswith("-") else 1.0
            dur = max(0.6, len(text) * 0.065 * slow)
            freq = 330 if voice.startswith("ru") else 550
            run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=f={freq}:d={dur:.2f}", mp3])
        else:
            asyncio.run(self._edge(text, voice, rate, mp3))
        run(["ffmpeg", "-y", "-i", mp3, "-ar", str(SR), "-ac", "1",
             "-sample_fmt", "s16", wav])
        os.remove(mp3)
        return wav

    @staticmethod
    async def _edge(text, voice, rate, out):
        import edge_tts
        for attempt in range(4):
            try:
                await edge_tts.Communicate(text, voice, rate=rate).save(out)
                return
            except Exception:
                if attempt == 3:
                    raise
                await asyncio.sleep(2 + attempt * 2)


# ---------------- кадры ----------------
class Painter:
    def __init__(self, out_dir):
        self.dir = out_dir
        self.bold = find_font(FONT_BOLD)
        self.reg = find_font(FONT_REG)
        self.cache = {}
        self.probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))

    def _wrap(self, text, font, max_w):
        words, lines, cur = text.split(), [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if self.probe.textlength(t, font=font) <= max_w:
                cur = t
            else:
                if cur:
                    lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines

    def _fit(self, text, path, size, min_size, max_w, max_lines):
        while True:
            font = ImageFont.truetype(path, size)
            lines = self._wrap(text, font, max_w)
            if len(lines) <= max_lines or size <= min_size:
                return font, lines, size
            size -= 6

    def frame(self, sk=None, ru=None, title=None, subtitle=None,
              hide_sk=False, hide_ru=False):
        sk, ru = shown(sk), shown(ru)
        key = (sk, ru, title, subtitle, hide_sk, hide_ru)
        if key in self.cache:
            return self.cache[key]
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        max_w = W - 240

        if title:
            f, lines, s = self._fit(title, self.bold, 110, 60, max_w, 3)
            blocks = [(lines, f, TITLE_COLOR, int(s * 1.2))]
            if subtitle:
                f2, l2, s2 = self._fit(subtitle, self.reg, 64, 40, max_w, 2)
                blocks.append((l2, f2, RU_COLOR, int(s2 * 1.25)))
        else:
            # словацкий всегда сверху, русский под ним — места фиксированные,
            # чтобы русский не прыгал, когда появляется словацкий
            f_sk, l_sk, s_sk = self._fit(sk or "", self.bold, 150, 70, max_w, 2)
            f_ru, l_ru, s_ru = self._fit(ru or "", self.reg, 84, 46, max_w, 3)
            if not sk:
                l_sk = []
            if not ru:
                l_ru = []
            blocks = [
                ([] if hide_sk else l_sk, f_sk, SK_COLOR, int(s_sk * 1.2), len(l_sk)),
                ([] if hide_ru else l_ru, f_ru, RU_COLOR, int(s_ru * 1.25), len(l_ru)),
            ]
            gap = 90 if (l_sk and l_ru) else 0
            total = blocks[0][3] * blocks[0][4] + gap + blocks[1][3] * blocks[1][4]
            y = (H - total) // 2
            for lines, font, color, lh, nlines in blocks:
                for line in lines:
                    w = d.textlength(line, font=font)
                    d.text(((W - w) / 2, y), line, font=font, fill=color)
                    y += lh
                y += lh * (nlines - len(lines)) + gap
            return self._save(img, key)

        gap = 70
        total = sum(len(l) * lh for l, _, _, lh in blocks) + gap * (len(blocks) - 1)
        y = (H - total) // 2
        for lines, font, color, lh in blocks:
            for line in lines:
                w = d.textlength(line, font=font)
                d.text(((W - w) / 2, y), line, font=font, fill=color)
                y += lh
            y += gap
        return self._save(img, key)

    def _save(self, img, key):
        p = os.path.join(self.dir, f"f{len(self.cache):05d}.png")
        img.save(p)
        self.cache[key] = p
        return p


# ---------------- таймлайн ----------------
class Timeline:
    """Копит звук (PCM 16 бит моно) и список кадров с моментом их появления."""

    def __init__(self):
        self.pcm = bytearray()
        self.shots = []          # (время начала, путь к кадру)
        self.chapters = []

    @property
    def t(self):
        return len(self.pcm) / 2 / SR

    def show(self, img):
        if self.shots and self.shots[-1][1] == img:
            return
        self.shots.append((self.t, img))

    def say(self, wav_path):
        with wave.open(wav_path, "rb") as w:
            self.pcm += w.readframes(w.getnframes())

    def pause(self, sec):
        self.pcm += b"\x00\x00" * int(sec * SR)


def wav_seconds(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / w.getframerate()


def pause_for(sk_wav):
    """Пауза на ответ: столько, сколько нужно, чтобы произнести ответ, плюс запас."""
    return max(PAUSE_MIN, min(PAUSE_MAX, PAUSE_BASE + PAUSE_FACTOR * wav_seconds(sk_wav)))


def speech_and_tail(path, threshold=300):
    """Сколько секунд в файле реально звучит речь и сколько тишины в его конце."""
    with wave.open(path, "rb") as w:
        rate = w.getframerate()
        samples = array.array("h", w.readframes(w.getnframes()))
    end = len(samples)
    while end > 0 and abs(samples[end - 1]) < threshold:
        end -= 1
    start = 0
    while start < end and abs(samples[start]) < threshold:
        start += 1
    return (end - start) / rate, (len(samples) - end) / rate


def repeat_pause(sk_wav):
    """Сколько тишины добавить после словацкого, чтобы успеть его повторить."""
    speech, tail = speech_and_tail(sk_wav)
    target = max(REPEAT_MIN, min(REPEAT_MAX, REPEAT_BASE + REPEAT_FACTOR * speech))
    return max(0.0, target - tail)


# ---------------- перемешивание части 4 ----------------
def _spread(items, rng):
    """Раскладывает повторы равномерно по уроку: одно и то же не чаще, чем раз в MIN_GAP шагов."""
    if not items:
        return []
    occ = []
    for idx, (sk, ru, reps) in enumerate(items):
        for k in range(reps):
            occ.append(((k + rng.uniform(0.25, 0.75)) / reps, idx))
    occ.sort()
    queue = [i for _, i in occ]
    last, out = {}, []
    while queue:
        pick = 0
        for gap in range(MIN_GAP, -1, -1):
            ok = [qi for qi, idx in enumerate(queue[:40]) if len(out) - last.get(idx, -10**6) >= gap]
            if ok:
                pick = ok[0]
                break
        idx = queue.pop(pick)
        last[idx] = len(out)
        out.append((items[idx][0], items[idx][1]))
    return out


def schedule(items, rng):
    """items: [(sk, ru, reps)] -> порядок части 4.
    Слова и фразы раскладываются отдельно, потом сплетаются так, чтобы
    после фразы шло слово («воздух»), а слова и фразы были равномерно по всему уроку."""
    shorts = _spread([it for it in items if len(it[0].split()) <= SHORT_MAX_WORDS], rng)
    longs = _spread([it for it in items if len(it[0].split()) > SHORT_MAX_WORDS], rng)
    out, i, j, run = [], 0, 0, 0
    S, L = len(shorts), len(longs)
    while i < S or j < L:
        if j >= L:
            take_long = False
        elif i >= S:
            take_long = True
        else:
            p_short, p_long = i / S, j / L          # какая доля каждого списка уже прозвучала
            if run >= MAX_LONG_RUN:
                # после фразы — слово, если только слова не убежали далеко вперёд
                take_long = p_short - p_long > 0.04
            else:
                take_long = p_long <= p_short
        if take_long:
            out.append(longs[j]); j += 1; run += 1
        else:
            out.append(shorts[i]); i += 1; run = 0
    return out


def schedule_mixed(new, old, rng):
    """Порядок части 4, когда есть старое: старое идёт ровно по всей части (30.12.2026).
    Раньше старые фразы (по одному повтору) собирались в середине, до 14 подряд.
    Два старых подряд — только если новое уже кончилось; после длинной фразы — слово, если получается."""
    if not old:
        return schedule(new, rng)
    if not new:
        return schedule(old, rng)

    def split(items):
        items = list(items)
        rng.shuffle(items)      # чтобы одиночные повторы не зависели от порядка в файле
        return [_spread([it for it in items if (len(it[0].split()) > SHORT_MAX_WORDS) == is_long], rng)
                for is_long in (False, True)]

    src = {"new": split(new), "old": split(old)}
    size = {k: len(v[0]) + len(v[1]) for k, v in src.items()}
    total = [len(src["new"][t]) + len(src["old"][t]) for t in (0, 1)]
    done, typed = {"new": 0, "old": 0}, [0, 0]
    out, prev_old, prev_long = [], False, False
    while done["new"] < size["new"] or done["old"] < size["old"]:
        new_left, old_left = size["new"] - done["new"], size["old"] - done["old"]
        want = "old" if (done["old"] + 0.5) / size["old"] <= (done["new"] + 0.5) / size["new"] else "new"
        if prev_old and new_left:
            want = "new"
        if not (old_left if want == "old" else new_left):
            want = "new" if want == "old" else "old"
        p_short = typed[0] / total[0] if total[0] else 1
        p_long = typed[1] / total[1] if total[1] else 1
        kind = int(p_short - p_long > 0.04 if prev_long else p_long <= p_short)
        if not src[want][kind]:
            kind = 1 - kind
        out.append(src[want][kind].pop(0))
        done[want] += 1
        typed[kind] += 1
        prev_old, prev_long = want == "old", kind == 1
    return out


# ---------------- какие старые слова повторять ----------------
# Повторяем в первую очередь «дурацкие» слова — не похожие на русские (prechádzka — прогулка),
# и то, что давно не звучало. Похожие (mäkký — мягкий) попадаются редко.
# Что дурацкое, а что нет — колонка «дурацкое» (да/нет) в Google-таблице, её размечает Claude,
# Настя правит прямо в таблице. Скрипт скачивает таблицу при сборке (копия — labels_cache.csv,
# если нет интернета). Для слов без пометки — автоматическая оценка hardness().
SHEET_CSV = ("https://docs.google.com/spreadsheets/d/1a79KoSmQPTTidQ2NmcNa_yReXw6gvsnCl57XTLgqYUk"
             "/gviz/tq?tqx=out:csv&sheet=%D0%A1%D0%BB%D0%BE%D0%B2%D0%B0%20%D0%B8%20%D1%84%D1%80%D0%B0%D0%B7%D1%8B")
LABELS_CACHE = "labels_cache.csv"
_SK2CY = [("ch", "х"), ("dž", "дж"), ("dz", "дз"), ("č", "ч"), ("š", "ш"), ("ž", "ж"), ("ľ", "ль"),
          ("ň", "нь"), ("ď", "дь"), ("ť", "ть"), ("ia", "я"), ("ie", "е"), ("iu", "ю"), ("ô", "о"),
          ("ä", "е"), ("c", "ц"), ("h", "г"), ("y", "и"), ("j", "й"), ("w", "в"), ("x", "кс"), ("q", "к")]
_LAT = dict(zip("abdefgiklmnoprstuvz", "абдефгиклмнопрстувз"))
SK_WORD_RE = re.compile(r"[a-záäčďéíĺľňóôŕšťúýž]+")


def _sk_cyr(w):
    w = unicodedata.normalize("NFD", w.lower())
    w = unicodedata.normalize("NFC", "".join(c for c in w if not unicodedata.combining(c) or c == "̌"))
    for a, b in _SK2CY:
        w = w.replace(a, b)
    return "".join(_LAT.get(c, c) for c in w)


def _ru_norm(w):
    return w.lower().replace("ё", "е").replace("ы", "и").replace("ь", "").replace("ъ", "").replace(ACUTE, "")


def _stem(w):
    return w[:max(4, len(w) - 2)]


def hardness(sk, ru):
    """0 — словацкое похоже на русский перевод, 1 — совсем не похоже."""
    ru = re.sub(r"\([^)]*\)", "", SAY_RE.sub(lambda m: m.group(1), ru)).lower()
    rws = [w for w in re.findall(r"[а-яё́]+", ru) if len(w) > 2]
    sws = [w for w in SK_WORD_RE.findall(SAY_RE.sub(lambda m: m.group(1), sk).lower()) if len(w) > 2]
    if not sws or not rws:
        return 0.5
    hard = [1 - max(difflib.SequenceMatcher(None, _stem(_ru_norm(_sk_cyr(s))),
                                            _stem(_ru_norm(r))).ratio() for r in rws) for s in sws]
    return max(hard) if len(sws) == 1 else sum(hard) / len(hard)


def load_labels(project):
    """norm(словацкое) -> True (дурацкое) / False — из таблицы, иначе из сохранённой копии."""
    import csv
    import io
    import urllib.request
    cache = os.path.join(project, LABELS_CACHE)
    text = None
    try:
        with urllib.request.urlopen(SHEET_CSV, timeout=15) as r:
            text = r.read().decode("utf-8")
        if "дурацкое" in text.split("\n", 1)[0]:
            with open(cache, "w", encoding="utf-8") as f:
                f.write(text)
        else:
            text = None
    except Exception:
        text = None
    if text is None:
        if not os.path.exists(cache):
            print("Пометки «дурацкое» не скачались и копии нет — подбираю по автоматической оценке.")
            return {}
        print("Таблица не скачалась — беру пометки «дурацкое» из сохранённой копии.")
        with open(cache, encoding="utf-8") as f:
            text = f.read()
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return {}
    head = rows[0]
    try:
        i_sk, i_lab = head.index("словацкий"), head.index("дурацкое")
    except ValueError:
        return {}
    out = {}
    for row in rows[1:]:
        if len(row) > i_lab and row[i_lab].strip().lower() in ("да", "нет"):
            out[norm(row[i_sk])] = row[i_lab].strip().lower() == "да"
    return out


def last_seen(project, num):
    """norm(словацкое) -> номер последнего урока, где это звучало (как новое, в [old] или в повторении)."""
    seen = {}
    root = os.path.join(project, LESSONS_DIR)
    for name in sorted(os.listdir(root)):
        m = re.fullmatch(r"lesson_(\d+)", name)
        if not m or int(m.group(1)) >= int(num):
            continue
        n = int(m.group(1))
        path = os.path.join(root, name, f"{name}.txt")
        if os.path.exists(path):
            _, s = parse_lesson(path)
            for sect in ("new_words", "new", "words", "phrases", "old", "short"):
                for sk, _ in s.get(sect, []):
                    seen[norm(sk)] = max(seen.get(norm(sk), 0), n)
        used = os.path.join(root, name, f"old_used_{n}.txt")
        if os.path.exists(used):
            with open(used, encoding="utf-8") as f:
                for line in f:
                    sk = line.split("|", 1)[0].strip()
                    if sk:
                        seen[norm(sk)] = max(seen.get(norm(sk), 0), n)
    return seen


def pick_old(cand, need, num, project, rng):
    """Взвешенный выбор старого: дурацкие и давно не звучавшие — чаще."""
    if need <= 0 or not cand:
        return []
    labels = load_labels(project) if project else {}
    seen = last_seen(project, num) if project else {}
    keyed = []
    for sk, ru in cand:
        lab = labels.get(norm(sk))
        h = (1.0 if lab else 0.12) if lab is not None else hardness(sk, ru)
        gap = int(num) - seen.get(norm(sk), int(num) - 10) if str(num).isdigit() else 10
        w = (0.05 + h ** 2) * (0.1 + min(max(gap - 1, 0), 9) / 9)
        keyed.append((rng.random() ** (1 / w), sk, ru))
    keyed.sort(reverse=True)
    return [(sk, ru) for _, sk, ru in keyed[:need]]


def is_theme(meta):
    return meta.get("theme_review", "").strip().lower() in ("yes", "да", "1")


def source_links(meta, project):
    """Блок описания «Где мы учили эти слова» по строке links: в файле урока."""
    nums = re.findall(r"\d+", meta.get("links", ""))
    if not nums:
        return []
    with open(os.path.join(project, LINKS_FILE), encoding="utf-8") as f:
        ids = dict(line.strip().split(",")[:2] for line in f if line[:1].isdigit())
    out = ["Где мы учили эти слова:"]
    for n in nums:
        if n not in ids:
            sys.exit(f"Нет ссылки на урок {n} в {LINKS_FILE}")
        src, _ = parse_lesson(os.path.join(project, LESSONS_DIR, f"lesson_{n}", f"lesson_{n}.txt"))
        out.append(f"Урок {n}. {src['title']}: https://youtu.be/{ids[n]}")
    return out + [""]


# ---------------- сборка урока ----------------
def build(meta, sec, tts, painter, seed, past=(), project=None):
    rng = random.Random(seed)
    tl = Timeline()
    num = meta.get("number", "")
    title = meta.get("title", "")
    theme = is_theme(meta)

    def narrate(key, card_title, card_sub=None):
        if key in CHAPTERS:
            name = CHAPTERS[key]
            if theme and key in ("new_all", "short"):
                name = THEME_CHAPTER if key == "new_all" else "Быстрое повторение слов"
            tl.chapters.append((tl.t, name))
        tl.show(painter.frame(title=card_title, subtitle=card_sub))
        tl.pause(0.5)
        text = meta.get(f"say_{key}", NARRATION[key])
        if key == "review" and meta.get("review_topic") and not meta.get("say_review"):
            text = f"Давайте вспомним, что мы выучили на {meta['review_topic']}. Просто послушайте."
        tl.say(tts.get(text, NARRATOR_VOICE))
        tl.pause(1.0)

    def ru_to_sk(sk, ru):
        tl.show(painter.frame(sk=sk, ru=ru, hide_sk=True))
        tl.say(tts.get(ru, RU_VOICE))
        sk_wav = tts.get(sk, SK_VOICE)
        tl.pause(pause_for(sk_wav))
        tl.show(painter.frame(sk=sk, ru=ru))
        tl.say(sk_wav)
        tl.pause(repeat_pause(sk_wav))

    # заставка
    tl.show(painter.frame(title=f"Урок {num}", subtitle=title))
    tl.pause(0.6)
    # что сказать в начале: строка intro: в файле урока, иначе «Тема урока — название.»
    # Номер урока диктор не произносит (он есть только на экране).
    tl.say(tts.get(meta.get("intro", f"Тема урока — {title[:1].lower() + title[1:]}."), NARRATOR_VOICE))
    tl.pause(1.2)

    # 1. повторение: просто словацкие фразы подряд, без перевода
    if sec.get("review"):
        narrate("review", "Вспоминаем прошлый урок")
        for sk, ru in sec["review"]:
            tl.show(painter.frame(sk=sk))
            tl.say(tts.get(sk, SK_VOICE))
            tl.pause(GAP_AFTER + 0.3)

    # 2. новое
    new_all = sec.get("new_words", []) + sec.get("new", [])
    if new_all:
        narrate("new_all", THEME_CHAPTER if theme else "Новые слова и фразы", "просто послушайте")
        for sk, ru in new_all:
            tl.show(painter.frame(sk=sk))
            tl.say(tts.get(sk, SK_VOICE))
            tl.pause(1.0)
        narrate("new_each", "Повторяем по одному" if theme else "Изучаем новые слова и фразы",
                "произносите и запоминайте")
        for sk, ru in new_all:
            tl.show(painter.frame(sk=sk, ru=ru, hide_ru=True))
            sk_wav = tts.get(sk, SK_VOICE)
            tl.say(sk_wav)
            tl.pause(repeat_pause(sk_wav))
            tl.show(painter.frame(sk=sk, ru=ru))
            tl.say(tts.get(ru, RU_VOICE))
            tl.pause(0.7)
            slow_wav = tts.get(sk, SK_VOICE, SLOW_RATE)
            tl.say(slow_wav)
            tl.pause(repeat_pause(slow_wav))

    # 3. короткие слова: русский -> пауза -> словацкий
    # 3. короткие слова: старые из прошлых уроков + новые слова этого урока
    short = list(sec.get("short", [])) + list(sec.get("new_words", []))
    if short:
        narrate("short", "Быстрое повторение слов" if theme else "Повторяем слова прошлых уроков", "вспомните, как это по-словацки")
        rng.shuffle(short)
        for sk, ru in short:
            ru_to_sk(sk, ru)

    # 4. говорим: всё вперемешку
    pool, n_new = [], 0
    for name in ("new", "new_words", "phrases", "words"):
        reps = int(meta.get(f"reps_{name}", REPS[name]))   # можно переопределить в файле урока
        for sk, ru in sec.get(name, []):
            pool.append((sk, ru, reps))
            n_new += reps
    reps_old = max(1, int(meta.get("reps_old", REPS["old"])))
    old = list(sec.get("old", []))
    share = float(meta.get("old_share", OLD_SHARE))
    if 0 < share < 1 and past:
        target = round(n_new * share / (1 - share))
        need = -(-max(0, target - len(old) * reps_old) // reps_old)
        taken_sk = {norm(sk) for s in sec.values() for sk, _ in s}
        taken_ru = {norm(ru) for name in ("new", "new_words", "phrases", "words", "old")
                    for _, ru in sec.get(name, [])}
        cand = [(sk, ru) for sk, ru in past
                if norm(sk) not in taken_sk and norm(ru) not in taken_ru]
        picked = pick_old(cand, need, meta.get("number", "0"), project,
                          random.Random(f"old-{meta.get('number', '')}-{seed}"))
        old += picked
        tl.old_used = picked
        if picked:
            labels = load_labels(project) if project else {}
            n_hard = sum(1 for sk, _ in picked if labels.get(norm(sk), True))
            print(f"Старое: {len(picked)} слов и фраз, из них дурацких {n_hard}")
    old_pool = [(sk, ru, reps_old) for sk, ru in old]
    n_old = len(old) * reps_old
    if n_new + n_old:
        print(f"Часть 4: новое — {n_new} повторов, старое — {n_old} "
              f"({len(old)} слов и фраз), это {round(100 * n_old / (n_new + n_old))} % старого")
    if pool or old_pool:
        narrate("speak", "Тренируем память", "переводите и произносите вслух")
        for sk, ru in schedule_mixed(pool, old_pool, rng):
            ru_to_sk(sk, ru)

    tl.show(painter.frame(title="Урок окончен", subtitle=f"Урок {num}"))
    tl.pause(0.5)
    tl.say(tts.get(meta.get("say_end", NARRATION["end"]), NARRATOR_VOICE))
    tl.pause(2.0)
    return tl


def fmt_time(sec):
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}" if sec < 3600 else f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def write_description(meta, sec, tl, path, project=None):
    num, title = meta.get("number", ""), meta.get("title", "")
    lines = [f"Урок {num}. {title}", ""]
    if meta.get("desc"):
        lines += [meta["desc"], ""]
    lines += PLAYLIST_LINKS + [""]
    theme = is_theme(meta)
    lines += ["Продолжение тренажёра словацкого языка в формате ddPoliglot после 135-го урока. "
              + ("Это повторение по теме: собрали слова и фразы из прошлых уроков и тренируем память: вы сами переводите "
                 if theme else
                 "Вспоминаем прошлый урок, учим новые слова и фразы, повторяем слова прошлых уроков и тренируем память: вы сами переводите ")
              + "с русского на словацкий в паузе.", ""]
    # YouTube требует, чтобы первая глава начиналась с 0:00 (заставку присоединяем к ней)
    chapters = [(0.0 if i == 0 else t, name) for i, (t, name) in enumerate(tl.chapters)]
    lines += ["Таймкоды:"] + [f"{fmt_time(t)} {name}" for t, name in chapters] + [""]
    if project:
        lines += source_links(meta, project)
    if sec.get("new_words"):
        lines += ["Слова:" if theme else "Новые слова:"] + [f"{shown(sk)} — {shown(ru)}" for sk, ru in sec["new_words"]] + [""]
    if sec.get("new"):
        lines += ["Фразы:" if theme else "Новые фразы:"] + [f"{shown(sk)} — {shown(ru)}" for sk, ru in sec["new"]] + [""]
    lines += [HASHTAGS]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def write_thumbnail(meta, path):
    """Обложка в общем стиле. Текст берётся из строки `thumb:` в файле урока
    (части через |), иначе — название урока."""
    thumb = meta.get("thumb") or meta.get("title", "")
    parts = [p.strip() for p in thumb.split("|") if p.strip()]
    tw, th = 1280, 720
    img = Image.new("RGB", (tw, th), "white")
    d = ImageDraw.Draw(img)
    for i, c in enumerate([(255, 255, 255), (11, 78, 162), (238, 28, 37)]):
        d.rectangle([0, i * th // 3, 34, (i + 1) * th // 3], fill=c)
    d.rectangle([0, 0, 34, th // 3], outline=(220, 220, 220))
    bold = find_font(FONT_BOLD)
    x = 90
    d.text((x, 60), "ТРЕНАЖЁР СЛОВАЦКОГО", font=ImageFont.truetype(bold, 44), fill=(150, 150, 150))
    d.text((x, 120), f"Урок {meta.get('number', '')}", font=ImageFont.truetype(bold, 150), fill=(238, 28, 37))
    y = 330
    for ln in parts[:2]:
        size = 104
        while size > 40 and d.textlength(ln, font=ImageFont.truetype(bold, size)) > tw - x - 60:
            size -= 4
        f = ImageFont.truetype(bold, size)
        d.text((x, y), ln, font=f, fill="black")
        y += int(size * 1.22)
    img.save(path)


def render(tl, out_path, tmp):
    wav_path = os.path.join(tmp, "audio.wav")
    with wave.open(wav_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(bytes(tl.pcm))
    total = tl.t

    # длительности кадров, выровненные по сетке FPS, чтобы не копилась рассинхронизация
    lst = os.path.join(tmp, "frames.txt")
    with open(lst, "w") as f:
        starts = [s for s, _ in tl.shots] + [total]
        for i, (_, img) in enumerate(tl.shots):
            a = round(starts[i] * FPS) / FPS
            b = round(starts[i + 1] * FPS) / FPS
            if b <= a:
                continue
            f.write(f"file '{img}'\nduration {b - a:.4f}\n")
        f.write(f"file '{tl.shots[-1][1]}'\n")

    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-i", wav_path,
         "-vf", f"fps={FPS},format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
         "-tune", "stillimage", "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
         "-shortest", "-movflags", "+faststart", out_path])
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lesson")
    ap.add_argument("output", nargs="?")
    ap.add_argument("--seed", type=int, default=1, help="другой номер — другой порядок")
    ap.add_argument("--fake", action="store_true", help="без интернета, тоны вместо голоса")
    a = ap.parse_args()

    if not shutil.which("ffmpeg"):
        sys.exit("Нужен ffmpeg: brew install ffmpeg")

    meta, sec = parse_lesson(a.lesson)
    if is_theme(meta):
        for k, v in THEME_NARRATION.items():
            meta.setdefault(f"say_{k}", v)
    num = meta.get("number") or re.sub(r"\D", "", os.path.basename(a.lesson)) or "x"
    # Один файл урока — в его папке lessons/lesson_НОМЕР. Если файл лежит снаружи, переносим его туда.
    project = os.path.dirname(os.path.abspath(__file__))
    src = os.path.abspath(a.lesson)
    if os.path.basename(os.path.dirname(src)) == f"lesson_{num}":
        lesson_dir = os.path.dirname(src)
    else:
        lesson_dir = os.path.join(project, LESSONS_DIR, f"lesson_{num}")
        os.makedirs(lesson_dir, exist_ok=True)
        dst = os.path.join(lesson_dir, f"lesson_{num}.txt")
        shutil.move(src, dst)
        print(f"Перенесла текст урока в {dst}")
        a.lesson = dst
    out = a.output or os.path.join(lesson_dir, f"lesson_{num}.mp4")
    cache = os.path.join(project, ".tts_cache" + ("_fake" if a.fake else ""))

    risky = risky_words(project)
    past = [(sk, ru) for sk, ru in collect_past(project, num) if not risky_in(ru, risky)]
    check_stress(project, meta, sec, past)

    tmp = tempfile.mkdtemp(prefix="lesson_")
    try:
        env = load_env(os.path.dirname(os.path.abspath(__file__)))
        tts = TTS(cache, a.fake,
                  azure_key=env.get("AZURE_SPEECH_KEY", ""),
                  azure_region=env.get("AZURE_SPEECH_REGION", "northeurope"))
        tts.risky_words = risky
        tts.ipa = load_stress_ipa(project)
        print(f"Озвучка: {tts.engine}. Озвучиваю и рисую кадры… "
              "(первый раз дольше, потом берётся из кэша)")
        tl = build(meta, sec, tts, Painter(tmp), a.seed, past, project)
        print("Собираю видео…")
        total = render(tl, out, tmp)
        mark_fake(out, a.fake)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # описание, обложка и проверка ударений — рядом с видео (если видео в другой папке, то там)
    out_dir = os.path.dirname(os.path.abspath(out))
    desc = os.path.join(out_dir, f"description_{num}.txt")
    thumb = os.path.join(out_dir, f"thumb_{num}.png")
    write_description(meta, sec, tl, desc, project)
    write_thumbnail(meta, thumb)
    with open(os.path.join(out_dir, f"old_used_{num}.txt"), "w", encoding="utf-8") as f:
        f.write("".join(f"{sk} | {ru}\n" for sk, ru in getattr(tl, "old_used", [])))
    check = write_stress_check(tts, os.path.join(out_dir, f"stress_check_{num}"))
    print(f"Готово: {os.path.abspath(out)}  ({int(total // 60)} мин {int(total % 60)} с)")
    print(f"Описание для YouTube: {desc}")
    print(f"Обложка: {thumb}")
    if check:
        print(f"Проверка ударений на слух: {check}  ({len(tts.stressed)} фраз со спорными словами — "
              "послушай перед загрузкой, список фраз в .txt рядом)")


def mark_fake(out, fake):
    """Метка рядом с видео, собранным с --fake: upload_youtube.py такое не загрузит."""
    if fake:
        open(out + ".fake", "w").close()
    elif os.path.exists(out + ".fake"):
        os.remove(out + ".fake")


def write_stress_check(tts, base):
    """Короткий файл: только русские фразы со спорными словами (если урок разрешил их через
    allow_risky), по одному разу, с паузой — проверить на слух до загрузки видео."""
    for ext in (".mp3", ".txt"):
        if os.path.exists(base + ext):
            os.remove(base + ext)
    if not tts.stressed:
        return None
    tmp = tempfile.mkdtemp(prefix="stress_")
    try:
        gap = os.path.join(tmp, "gap.wav")
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"anullsrc=r={SR}:cl=mono", "-t", "0.8",
             "-sample_fmt", "s16", gap])
        lst = os.path.join(tmp, "list.txt")
        with open(lst, "w", encoding="utf-8") as f:
            for wav in tts.stressed.values():
                f.write(f"file '{wav}'\nfile '{gap}'\n")
        run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst,
             "-c:a", "libmp3lame", "-q:a", "4", base + ".mp3"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    with open(base + ".txt", "w", encoding="utf-8") as f:
        f.write("Фразы со спорными словами, в том порядке, как звучат в stress_check.mp3.\n"
                "Если голос поставил ударение не туда — пришли слово.\n\n")
        for i, said in enumerate(tts.stressed, 1):
            f.write(f"{i}. {said}\n")
    return base + ".mp3"


if __name__ == "__main__":
    main()

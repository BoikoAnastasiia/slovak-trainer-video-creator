#!/usr/bin/env python3
"""Загрузка готового урока или сценки на YouTube через официальный YouTube Data API.

  source .venv/bin/activate
  python3 upload_youtube.py --login                      вход, один раз (откроется браузер)
  python3 upload_youtube.py lessons/lesson_199 --check   только проверить, ничего не загружая
  python3 upload_youtube.py lessons/lesson_199           загрузить и сразу опубликовать
  python3 upload_youtube.py scenes/scene_23 --private    загрузить закрытым (для пробы)

Название — 1-я строка описания, описание — остальное, обложка — thumb, плейлист — по папке.
Ключ приложения (client_secret*.json) и вход (token.json) лежат в .youtube/ — в git не идут.
Полей Type и Level (категория «Образование») в API нет, их ставим в Studio.
"""
import argparse
import csv
import glob
import os
import re
import sys
import time

PROJECT = os.path.dirname(os.path.abspath(__file__))
SECRETS = os.path.join(PROJECT, ".youtube")
TOKEN = os.path.join(SECRETS, "token.json")
LINKS = os.path.join(PROJECT, "youtube_links.csv")
SCOPES = ["https://www.googleapis.com/auth/youtube"]
CHANNEL = "UCVv0YrTd8fMsiljid18zGhw"
PLAYLISTS = {"lesson": "PLTGj_Gtnsr5U", "scene": "PLYj9L9A_aaUo"}
CATEGORY_EDUCATION = "27"
CHUNK = 8 * 1024 * 1024
RETRY_STATUS = {500, 502, 503, 504}


def read_item(folder):
    """Собирает всё для загрузки из папки урока или сценки. Возвращает (данные, ошибки)."""
    folder = os.path.abspath(folder)
    if os.path.isfile(folder):
        folder = os.path.dirname(folder)
    m = re.fullmatch(r"(lesson|scene)_(\d+)", os.path.basename(folder))
    if not m or not os.path.isdir(folder):
        sys.exit("Нужна папка урока или сценки, например lessons/lesson_199 или scenes/scene_23")
    kind, num = m.groups()
    suffix = num if kind == "lesson" else f"scene_{num}"
    item = {
        "kind": kind, "num": num,
        "text": os.path.join(folder, f"{kind}_{num}.txt"),
        "video": os.path.join(folder, f"{kind}_{num}.mp4"),
        "desc": os.path.join(folder, f"description_{suffix}.txt"),
        "thumb": os.path.join(folder, f"thumb_{suffix}.png"),
    }
    errors = [f"нет файла {os.path.relpath(item[k], PROJECT)}"
              for k in ("text", "video", "desc", "thumb") if not os.path.exists(item[k])]
    if errors:
        return item, errors

    if os.path.exists(item["video"] + ".fake"):
        errors.append("видео собрано с --fake (тоны вместо голоса) — пересобери без --fake")
    if os.path.getmtime(item["video"]) < os.path.getmtime(item["text"]):
        errors.append("видео старее текста — пересобери")

    with open(item["desc"], encoding="utf-8") as f:
        title, _, body = f.read().partition("\n")
    item["title"], item["body"] = title.strip(), body.strip()
    if not item["title"] or not item["body"]:
        errors.append("в описании нет названия или текста")
    if len(item["title"]) > 100:
        errors.append(f"название длиннее 100 знаков ({len(item['title'])})")
    if len(item["body"]) > 5000:
        errors.append(f"описание длиннее 5000 знаков ({len(item['body'])})")
    if re.search(r"[<>]", item["title"] + item["body"]):
        errors.append("в названии или описании есть < или > — YouTube их не принимает")
    return item, errors


def known_links():
    with open(LINKS, encoding="utf-8", newline="") as f:
        return {row[0]: row[1] for row in csv.reader(f) if len(row) > 1}


def save_link(num, code):
    with open(LINKS, encoding="utf-8") as f:
        text = f.read()
    with open(LINKS, "a", encoding="utf-8") as f:
        f.write(("" if text.endswith("\n") else "\n") + f"{num},{code}\n")


def save_token(creds):
    os.makedirs(SECRETS, mode=0o700, exist_ok=True)
    fd = os.open(TOKEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(creds.to_json())


def login():
    from google_auth_oauthlib.flow import InstalledAppFlow
    found = glob.glob(os.path.join(SECRETS, "client_secret*.json"))
    if len(found) != 1:
        sys.exit("В папке .youtube должен лежать ровно один файл client_secret….json "
                 f"(сейчас: {len(found)}).")
    flow = InstalledAppFlow.from_client_secrets_file(found[0], SCOPES)
    creds = flow.run_local_server(
        port=0, prompt="consent", access_type="offline",
        authorization_prompt_message="Открываю браузер. Если не открылся, вот ссылка:\n{url}",
        success_message="Готово, вход выполнен. Это окно можно закрыть.")
    save_token(creds)
    return creds


def service():
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    if not os.path.exists(TOKEN):
        sys.exit("Ещё нет входа. Запусти: python3 upload_youtube.py --login")
    creds = Credentials.from_authorized_user_file(TOKEN, SCOPES)
    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError:
            sys.exit("Вход больше не действует. Запусти: python3 upload_youtube.py --login")
        save_token(creds)
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def check_channel(yt):
    """Убеждаемся, что вошли в нужный канал. Возвращает плейлист всех загрузок."""
    got = yt.channels().list(part="snippet,contentDetails", mine=True).execute().get("items", [])
    if not got or got[0]["id"] != CHANNEL:
        name = got[0]["snippet"]["title"] if got else "канала нет"
        sys.exit(f"Вход сделан не в тот канал ({name}). Запусти --login и выбери нужный канал.")
    print(f"Канал: {got[0]['snippet']['title']}")
    return got[0]["contentDetails"]["relatedPlaylists"]["uploads"]


def same_number(yt, uploads, item):
    """Ищет на канале видео с тем же номером («Урок 199.» / «Сценка 23.»), чтобы не залить дважды."""
    word = "Урок" if item["kind"] == "lesson" else "Сценка"
    pat = re.compile(rf"\b{word} {item['num']}\b")
    req = yt.playlistItems().list(part="snippet", playlistId=uploads, maxResults=50)
    while req:
        res = req.execute()
        for it in res.get("items", []):
            if pat.search(it["snippet"]["title"]):
                return it["snippet"]["resourceId"]["videoId"], it["snippet"]["title"]
        req = yt.playlistItems().list_next(req, res)
    return None


def upload(yt, item, privacy):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    body = {
        "snippet": {"title": item["title"], "description": item["body"],
                    "categoryId": CATEGORY_EDUCATION, "defaultAudioLanguage": "ru"},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
        "paidProductPlacementDetails": {"hasPaidProductPlacement": False},
    }
    media = MediaFileUpload(item["video"], mimetype="video/mp4", chunksize=CHUNK, resumable=True)
    req = yt.videos().insert(part=",".join(body), body=body, media_body=media)
    done, fails = None, 0
    while done is None:
        try:
            status, done = req.next_chunk()
            fails = 0
            if status:
                print(f"  загружено {int(status.progress() * 100)} %", flush=True)
        except (HttpError, OSError) as e:
            if isinstance(e, HttpError) and e.resp.status not in RETRY_STATUS:
                raise
            fails += 1
            if fails > 6:
                raise
            print(f"  связь прервалась, продолжаю через {2 ** fails} с", flush=True)
            time.sleep(2 ** fails)
    return done["id"]


def finish(yt, item, code):
    """Обложка и плейлист. Видео уже на YouTube, поэтому ошибка здесь не должна ничего терять."""
    from googleapiclient.http import MediaFileUpload
    steps = {
        "обложка": lambda: yt.thumbnails().set(
            videoId=code, media_body=MediaFileUpload(item["thumb"], mimetype="image/png")).execute(),
        "плейлист": lambda: yt.playlistItems().insert(part="snippet", body={"snippet": {
            "playlistId": PLAYLISTS[item["kind"]],
            "resourceId": {"kind": "youtube#video", "videoId": code}}}).execute(),
    }
    failed = []
    for name, step in steps.items():
        try:
            step()
            print(f"  {name}: есть")
        except Exception as e:
            failed.append(name)
            print(f"  {name}: НЕ получилось — {e}")
    return failed


def verify(yt, code, privacy):
    got = yt.videos().list(part="snippet,status,paidProductPlacementDetails", id=code).execute()
    if not got.get("items"):
        return ["видео не находится по коду"]
    v, bad = got["items"][0], []
    if v["status"]["privacyStatus"] != privacy:
        bad.append(f"доступ {v['status']['privacyStatus']}, а нужен {privacy}")
    if v["status"].get("selfDeclaredMadeForKids") is not False:
        bad.append("не отмечено «не для детей»")
    if v["snippet"].get("defaultAudioLanguage") != "ru":
        bad.append("не стоит язык видео")
    if v["snippet"].get("categoryId") != CATEGORY_EDUCATION:
        bad.append("не стоит категория «Образование»")
    return bad


def main():
    ap = argparse.ArgumentParser(description="Загрузка урока или сценки на YouTube")
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--login", action="store_true", help="войти в Google (один раз)")
    ap.add_argument("--check", action="store_true", help="только проверить файлы")
    ap.add_argument("--private", action="store_true", help="загрузить закрытым")
    ap.add_argument("--again", action="store_true", help="загрузить, даже если такой номер уже есть")
    a = ap.parse_args()

    if a.login:
        login()
        check_channel(service())
        print("Вход сохранён.")
        return
    if not a.folder:
        ap.error("укажи папку урока или сценки")

    item, errors = read_item(a.folder)
    old = known_links().get(item["num"]) if item["kind"] == "lesson" else None
    if old and not a.again:
        errors.append(f"урок {item['num']} уже опубликован: https://youtu.be/{old}")
    if "title" in item:
        size = os.path.getsize(item["video"]) / 1e6
        print(f"{item['title']}\nВидео {size:.1f} МБ, описание {len(item['body'])} знаков")
    if errors:
        sys.exit("Не загружаю:\n- " + "\n- ".join(errors))
    if a.check:
        print("Файлы в порядке.")
        return

    yt = service()
    uploads = check_channel(yt)
    if not a.again:
        dup = same_number(yt, uploads, item)
        if dup:
            sys.exit(f"Не загружаю: на канале уже есть «{dup[1]}» https://youtu.be/{dup[0]}")

    privacy = "private" if a.private else "public"
    code = upload(yt, item, privacy)
    print(f"Загружено: https://youtu.be/{code}", flush=True)
    if item["kind"] == "lesson" and privacy == "public":
        if old:
            print(f"В youtube_links.csv у урока {item['num']} старый код {old} — замени на {code}")
        else:
            save_link(item["num"], code)
    problems = [f"не поставлено: {x}" for x in finish(yt, item, code)] + verify(yt, code, privacy)
    if problems:
        sys.exit("Видео на YouTube, но проверь:\n- " + "\n- ".join(problems))
    print("Всё на месте. Осталось в Studio: Type и Level.")


if __name__ == "__main__":
    main()

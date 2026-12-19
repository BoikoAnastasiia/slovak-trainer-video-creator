#!/bin/bash
# Двойной клик -> собирает уроки lessons/lesson_НОМЕР/lesson_НОМЕР.txt, у которых
#   - ещё нет видео, или
#   - видео старее текста урока или скрипта make_lesson.py (значит, что-то поменяли).
# Новый урок можно положить и в корень как lesson_НОМЕР.txt — он сам переедет в lessons/lesson_НОМЕР/.
# Сценки (scenes/) этот файл не собирает — для них make_scene.py.
cd "$(dirname "$0")" || exit 1
source .venv/bin/activate

for F in $(ls lesson_*.txt 2>/dev/null); do
  NUM=$(echo "$F" | tr -cd '0-9')
  mkdir -p "lessons/lesson_$NUM"
  mv -f "$F" "lessons/lesson_$NUM/lesson_$NUM.txt"
done

built=0
for LESSON in $(ls lessons/lesson_*/lesson_*.txt 2>/dev/null | sort -V); do
  DIR=$(dirname "$LESSON")
  NUM=$(basename "$DIR" | tr -cd '0-9')
  MP4="$DIR/lesson_$NUM.mp4"
  if [ -f "$MP4" ] && [ "$MP4" -nt "$LESSON" ] && [ "$MP4" -nt make_lesson.py ]; then
    continue
  fi
  echo
  echo "=== Собираю урок $NUM ==="
  if python3 make_lesson.py "$LESSON"; then
    built=$((built + 1)); LAST="$DIR"
  else
    echo "Урок $NUM не собрался, смотри ошибку выше."
  fi
done

echo
if [ "$built" -eq 0 ]; then
  echo "Все уроки уже собраны и актуальны."
else
  echo "Собрано уроков: $built"
  open "$LAST"
fi
read -p "Нажми Enter, чтобы закрыть окно."

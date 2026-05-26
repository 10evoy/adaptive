"""
Импорт всех задач из data/sdamgia_tasks.json и data/euler_tasks.json в БД.

Маппинг тем:
  sdamgia "Вероятность событий"  → темы: Классическая вероятность, Операции над событиями,
                                          Независимые события, Условная вероятность,
                                          Аксиоматика и сложение вероятностей
  sdamgia "Вероятность (базовая)" → темы: Случайные события, Классическая вероятность
  sdamgia "Комбинаторика"         → темы: Комбинаторика, Множества и комбинаторика, Перебор вариантов
  euler   topic_hint "combinatorics" → Комбинаторика
  euler   topic_hint "probability"   → Классическая вероятность
  euler   (остальные)                → Случайные события

Запуск: venv/bin/python scripts/import_all_tasks.py
"""
import sys
import os
import json
import random

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import SessionLocal
from app.models.task import Task
from app.models.topic import Topic

# ─────────────────────────────────────────────────────────────────────────────
# Маппинг: theme_name из JSON → список названий тем в нашей БД
# Задача будет привязана к одной из тем случайно (для разнообразия)
# ─────────────────────────────────────────────────────────────────────────────
SDAMGIA_THEME_MAP = {
    "Вероятность событий": [
        "Классическая вероятность",
        "Операции над событиями",
        "Независимые события",
        "Условная вероятность",
        "Аксиоматика и сложение вероятностей",
    ],
    "Вероятность (базовая)": [
        "Случайные события",
        "Классическая вероятность",
    ],
    "Комбинаторика": [
        "Комбинаторика",
        "Множества и комбинаторика",
        "Перебор вариантов",
    ],
}

EULER_TOPIC_MAP = {
    "combinatorics": ["Комбинаторика", "Множества и комбинаторика"],
    "probability":   ["Классическая вероятность", "Аксиоматика и сложение вероятностей"],
    "statistics":    ["Статистика и анализ данных", "Числовые характеристики СВ"],
    "sequences":     ["Случайные величины"],
}

# Сложность по классу (grade)
GRADE_DIFFICULTY = {7: 1, 8: 2, 9: 3}


def pick_topic(topic_names: list, topics_by_name: dict) -> Topic | None:
    """Выбрать случайную тему из списка, которая есть в БД."""
    random.shuffle(topic_names)
    for name in topic_names:
        if name in topics_by_name:
            return topics_by_name[name]
    return None


def import_sdamgia(db, topics_by_name: dict) -> int:
    with open("data/sdamgia_tasks.json", encoding="utf-8") as f:
        data = json.load(f)

    count = 0
    skipped = 0
    for item in data:
        theme = item.get("theme_name", "")
        topic_names = SDAMGIA_THEME_MAP.get(theme)
        if not topic_names:
            skipped += 1
            continue

        topic = pick_topic(list(topic_names), topics_by_name)
        if not topic:
            skipped += 1
            continue

        text = (item.get("text") or "").strip()
        if not text:
            skipped += 1
            continue

        grade = item.get("grade") or 9
        difficulty = GRADE_DIFFICULTY.get(grade, 2)

        tags = item.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]

        task = Task(
            text=text,
            answer=(item.get("answer") or "").strip() or None,
            solution=(item.get("solution") or "").strip() or None,
            topic_id=topic.id,
            difficulty=difficulty,
            skills=[],   # будет заполнено ИИ-разметкой
            tags=tags,
            is_approved=True,   # импортируем как одобренные (источник — ОГЭ)
            ai_confidence=None,
        )
        db.add(task)
        count += 1

    db.commit()
    print(f"  sdamgia: импортировано {count}, пропущено {skipped}")
    return count


def import_euler(db, topics_by_name: dict) -> int:
    with open("data/euler_tasks.json", encoding="utf-8") as f:
        data = json.load(f)

    count = 0
    skipped = 0
    for item in data:
        hint = (item.get("topic_hint") or "").lower()
        topic_names = None
        for key, names in EULER_TOPIC_MAP.items():
            if key in hint:
                topic_names = names
                break
        if not topic_names:
            topic_names = ["Случайные события"]

        topic = pick_topic(list(topic_names), topics_by_name)
        if not topic:
            skipped += 1
            continue

        text = (item.get("text") or "").strip()
        title = (item.get("title") or "").strip()
        if title and title not in text:
            text = f"{title}\n\n{text}" if text else title
        if not text:
            skipped += 1
            continue

        difficulty = item.get("difficulty") or 3
        tags = item.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]

        task = Task(
            text=text,
            answer=(item.get("answer") or "").strip() or None,
            solution=(item.get("solution") or "").strip() or None,
            topic_id=topic.id,
            difficulty=difficulty,
            skills=[],
            tags=tags,
            is_approved=True,
            ai_confidence=None,
        )
        db.add(task)
        count += 1

    db.commit()
    print(f"  euler: импортировано {count}, пропущено {skipped}")
    return count


def main():
    db = SessionLocal()
    try:
        # Загрузить все темы из БД
        all_topics = db.query(Topic).all()
        if not all_topics:
            print("❌ Темы не найдены в БД. Сначала запустите scripts/seed_data.py")
            return

        topics_by_name = {t.name: t for t in all_topics}
        print(f"Найдено тем в БД: {len(topics_by_name)}")
        print("Темы:", list(topics_by_name.keys()))

        # Считать сколько задач уже есть
        existing = db.query(Task).count()
        print(f"\nЗадач в БД до импорта: {existing}")

        print("\nИмпорт sdamgia...")
        n1 = import_sdamgia(db, topics_by_name)

        print("Импорт euler...")
        n2 = import_euler(db, topics_by_name)

        total = db.query(Task).count()
        print(f"\n✅ Готово! Добавлено {n1 + n2} задач.")
        print(f"   Всего задач в БД: {total}")

        # Статистика по темам
        print("\nЗадач по темам:")
        for topic in sorted(all_topics, key=lambda t: t.order_index):
            cnt = db.query(Task).filter(Task.topic_id == topic.id).count()
            print(f"  {cnt:4d}  {topic.grade}кл. {topic.name}")

    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка: {e}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


if __name__ == "__main__":
    main()

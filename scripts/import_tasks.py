"""
Скрипт импорта задач из JSON-файлов (результатов парсеров) в БД.

Использование:
    # Импорт из sdamgia
    python scripts/import_tasks.py --source data/sdamgia_tasks.json

    # Импорт из Project Euler
    python scripts/import_tasks.py --source data/euler_tasks.json

    # Импорт обоих
    python scripts/import_tasks.py --source data/sdamgia_tasks.json data/euler_tasks.json

    # Только сохранить в БД без дубликатов
    python scripts/import_tasks.py --source data/sdamgia_tasks.json --skip-existing
"""
import argparse
import json
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import SessionLocal, engine
from app.core.database import Base
from app.models.topic import Topic
from app.models.task import Task

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)

# Создать таблицы если не существуют
Base.metadata.create_all(bind=engine)

# Маппинг topic_hint → название темы в нашей БД (15 тем, ФГОС 7–9 кл.)
TOPIC_NAME_MAP = {
    # 7 класс
    "tables_diagrams":        "Таблицы и диаграммы",
    "descriptive_statistics": "Описательная статистика",
    "random_events":          "Случайные события",
    "enumeration":            "Перебор вариантов",
    # 8 класс
    "weighted_mean":          "Взвешенное среднее и меры центра",
    "sets_combinatorics":     "Множества и комбинаторика",
    "classical_probability":  "Классическая вероятность",
    "event_operations":       "Операции над событиями",
    "independent_events":     "Независимые события",
    # 9 класс
    "combinatorics":          "Комбинаторика",
    "probability_axioms":     "Аксиоматика и сложение вероятностей",
    "conditional_probability":"Условная вероятность",
    "random_variables":       "Случайные величины",
    "rv_characteristics":     "Числовые характеристики СВ",
    "statistics_analysis":    "Статистика и анализ данных",
}

# Маппинг theme_name (sdamgia) → topic_hint
# sdamgia темы: "Вероятность событий" (9 кл.), "Вероятность (базовая)" (7 кл.), "Комбинаторика" (8 кл.)
SDAMGIA_THEME_MAP = {
    "Вероятность событий":  "probability_axioms",   # ОГЭ задачи — сложение/умножение вероятностей
    "Вероятность (базовая)":"classical_probability", # Базовый уровень — классическое определение
    "Комбинаторика":        "combinatorics",         # Комбинаторика 9 кл.
}


def get_or_create_topic(db, topic_name: str, grade: int = 9) -> Topic | None:
    """Найти тему по имени или вернуть None если не найдена."""
    topic = db.query(Topic).filter(Topic.name == topic_name).first()
    if not topic:
        logger.warning("Тема '%s' не найдена в БД. Пропускаем привязку к теме.", topic_name)
    return topic


def task_exists(db, source: str, source_id: int) -> bool:
    """Проверить, существует ли задача с таким source_id."""
    from sqlalchemy import text
    tag = f"{source}#{source_id}"
    result = db.execute(
        text("SELECT 1 FROM tasks WHERE :tag = ANY(tags) LIMIT 1"),
        {"tag": tag}
    ).fetchone()
    return result is not None


def import_task(db, task_data: dict, skip_existing: bool = True) -> Task | None:
    """Импортировать одну задачу в БД."""
    from sqlalchemy import text
    source = task_data.get("source", "unknown")
    source_id = task_data.get("source_id")

    # Проверить дубликат
    if skip_existing and source_id:
        tag = f"{source}#{source_id}"
        result = db.execute(
            text("SELECT 1 FROM tasks WHERE :tag = ANY(tags) LIMIT 1"),
            {"tag": tag}
        ).fetchone()
        if result is not None:
            return None  # Уже существует

    # Определить тему
    topic_id = None
    topic_hint = task_data.get("topic_hint")
    theme_name = task_data.get("theme_name")

    # Для sdamgia: использовать theme_name
    if theme_name and theme_name in SDAMGIA_THEME_MAP:
        topic_hint = SDAMGIA_THEME_MAP[theme_name]

    if topic_hint and topic_hint in TOPIC_NAME_MAP:
        topic_name = TOPIC_NAME_MAP[topic_hint]
        topic = get_or_create_topic(db, topic_name)
        if topic:
            topic_id = topic.id

    # Подготовить теги
    tags = list(task_data.get("tags", []))
    if source_id:
        tags.append(f"{source}#{source_id}")
    tags = list(set(tags))  # Дедупликация

    # Определить сложность
    difficulty = task_data.get("difficulty")
    if difficulty is None:
        # Для sdamgia задач — сложность 1-2 (ОГЭ базовый уровень)
        difficulty = 2

    task = Task(
        text=task_data["text"],
        answer=task_data.get("answer", ""),
        solution=task_data.get("solution", ""),
        topic_id=topic_id,
        difficulty=difficulty,
        skills=[],  # Будет заполнено ИИ-разметкой
        tags=tags,
        is_approved=False,  # Требует подтверждения учителем
        ai_confidence=None,
    )
    db.add(task)
    return task


def import_from_file(
    filepath: str,
    skip_existing: bool = True,
    dry_run: bool = False,
) -> dict:
    """
    Импортировать задачи из JSON-файла.

    Returns:
        {"imported": int, "skipped": int, "errors": int}
    """
    if not os.path.exists(filepath):
        logger.error("Файл не найден: %s", filepath)
        return {"imported": 0, "skipped": 0, "errors": 1}

    with open(filepath, encoding="utf-8") as f:
        tasks_data = json.load(f)

    logger.info("Загружено %d задач из %s", len(tasks_data), filepath)

    stats = {"imported": 0, "skipped": 0, "errors": 0}

    if dry_run:
        logger.info("DRY RUN — задачи не будут сохранены в БД")
        for task_data in tasks_data[:5]:
            logger.info("  Пример: %s...", task_data.get("text", "")[:80])
        return stats

    db = SessionLocal()
    try:
        batch_size = 50
        for i, task_data in enumerate(tasks_data):
            try:
                task = import_task(db, task_data, skip_existing=skip_existing)
                if task is None:
                    stats["skipped"] += 1
                else:
                    stats["imported"] += 1

                # Коммит батчами
                if (i + 1) % batch_size == 0:
                    db.commit()
                    logger.info(
                        "  Прогресс: %d/%d (импортировано: %d, пропущено: %d)",
                        i + 1, len(tasks_data), stats["imported"], stats["skipped"]
                    )

            except Exception as e:
                logger.error("Ошибка импорта задачи %d: %s", i, e)
                stats["errors"] += 1
                db.rollback()

        db.commit()
        logger.info(
            "Импорт завершён: импортировано=%d, пропущено=%d, ошибок=%d",
            stats["imported"], stats["skipped"], stats["errors"]
        )
    finally:
        db.close()

    return stats


def main():
    parser = argparse.ArgumentParser(description="Импорт задач из JSON в БД")
    parser.add_argument(
        "--source", nargs="+", required=True,
        help="Пути к JSON-файлам с задачами"
    )
    parser.add_argument(
        "--skip-existing", action="store_true", default=True,
        help="Пропускать уже существующие задачи (по умолчанию: True)"
    )
    parser.add_argument(
        "--dry-run", action="store_true", default=False,
        help="Только показать что будет импортировано, не сохранять"
    )
    args = parser.parse_args()

    total_stats = {"imported": 0, "skipped": 0, "errors": 0}

    for filepath in args.source:
        logger.info("\n=== Импорт из %s ===", filepath)
        stats = import_from_file(
            filepath,
            skip_existing=args.skip_existing,
            dry_run=args.dry_run,
        )
        for key in total_stats:
            total_stats[key] += stats[key]

    logger.info("\n=== ИТОГО ===")
    logger.info("Импортировано: %d", total_stats["imported"])
    logger.info("Пропущено (дубликаты): %d", total_stats["skipped"])
    logger.info("Ошибок: %d", total_stats["errors"])

    # Показать статистику БД
    db = SessionLocal()
    try:
        total_tasks = db.query(Task).count()
        approved_tasks = db.query(Task).filter(Task.is_approved == True).count()
        logger.info("\nВ БД сейчас:")
        logger.info("  Всего задач: %d", total_tasks)
        logger.info("  Одобренных: %d", approved_tasks)
        logger.info("  Ожидают разметки: %d", total_tasks - approved_tasks)
    finally:
        db.close()


if __name__ == "__main__":
    main()

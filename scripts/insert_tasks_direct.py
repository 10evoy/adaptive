"""
Прямая вставка задач в БД через SQLAlchemy.
Принимает список задач как Python-литерал через stdin или аргумент.

Использование:
    python scripts/insert_tasks_direct.py
"""
import os
import sys
import json
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import SessionLocal
from app.models.topic import Topic
from app.models.task import Task

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)


def insert_tasks(tasks: list[dict]) -> int:
    """Вставить список задач в БД. Возвращает число вставленных задач."""
    db = SessionLocal()
    inserted = 0
    skipped = 0
    try:
        # Кэш тем: name -> id
        topic_cache = {}
        for t in db.query(Topic).all():
            topic_cache[t.name] = t.id

        for task_data in tasks:
            topic_name = task_data.get("topic_name", "")
            topic_id = topic_cache.get(topic_name)
            if not topic_id:
                logger.warning("Тема не найдена: %s — пропускаем задачу", topic_name)
                skipped += 1
                continue

            # Проверка дубликата по тексту
            existing = db.query(Task).filter(Task.text == task_data["text"]).first()
            if existing:
                logger.info("Задача уже существует (id=%d), пропускаем", existing.id)
                skipped += 1
                continue

            task = Task(
                text=task_data["text"],
                answer=task_data.get("answer", ""),
                solution=task_data.get("solution", ""),
                topic_id=topic_id,
                difficulty=task_data.get("difficulty", 2),
                skills=task_data.get("skills", [topic_name]),
                tags=task_data.get("tags", []),
                is_approved=True,
                ai_confidence=1.0,
            )
            db.add(task)
            inserted += 1

        db.commit()
        logger.info("Вставлено: %d, пропущено: %d", inserted, skipped)
        return inserted
    except Exception as e:
        db.rollback()
        logger.error("Ошибка при вставке: %s", e)
        raise
    finally:
        db.close()


if __name__ == "__main__":
    # Читаем JSON из stdin
    data = json.load(sys.stdin)
    count = insert_tasks(data)
    print(f"OK: вставлено {count} задач")

"""
Скрипт очистки задач не по теме (другой предмет, мусорный текст).

Логика:
1. Найти задачи с ai_confidence=0 и без темы (topic=null в ответе ИИ)
   — это задачи, которые ИИ не смог классифицировать
2. Пометить их тегом "other_subject"
3. Удалить помеченные задачи из БД

Дополнительно:
- --delete-short: удалить задачи с ai_confidence IS NULL и коротким текстом
  (никогда не отправлялись в API, отфильтрованы по --min-length)

Использование:
    # Показать сколько задач будет помечено/удалено (dry-run)
    python scripts/cleanup_tasks.py --dry-run

    # Пометить задачи тегом other_subject (без удаления)
    python scripts/cleanup_tasks.py --mark-only

    # Пометить и удалить задачи с ai_confidence=0
    python scripts/cleanup_tasks.py --delete

    # Удалить только уже помеченные (если --mark-only уже запускался)
    python scripts/cleanup_tasks.py --delete-marked

    # Удалить короткие мусорные задачи (ai_confidence IS NULL, len < 50)
    python scripts/cleanup_tasks.py --delete-short

    # Dry-run для коротких задач
    python scripts/cleanup_tasks.py --delete-short --dry-run
"""
import argparse
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import or_, func

from app.core.database import SessionLocal, Base, engine
from app.models.task import Task

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)

Base.metadata.create_all(bind=engine)

# Тег для пометки задач не по теме
OTHER_SUBJECT_TAG = "other_subject"

# Минимальная длина текста задачи (задачи короче считаются мусором)
DEFAULT_MIN_LENGTH = 50


def get_unclassified_tasks(db) -> list[Task]:
    """
    Найти задачи, которые ИИ не смог классифицировать:
    - ai_confidence = 0.0 (ИИ вернул null для темы)
    - is_approved = False
    - тег other_subject ещё не проставлен
    """
    tasks = db.query(Task).filter(
        Task.ai_confidence == 0.0,
        Task.is_approved == False,  # noqa: E712
        ~Task.tags.any(OTHER_SUBJECT_TAG),
    ).order_by(Task.id.asc()).all()
    return tasks


def get_short_unannotated_tasks(db, min_length: int = DEFAULT_MIN_LENGTH) -> list[Task]:
    """
    Найти задачи, которые никогда не отправлялись в API:
    - ai_confidence IS NULL (не аннотированы)
    - длина текста < min_length (короткий/мусорный текст)
    - is_approved = False
    """
    tasks = db.query(Task).filter(
        Task.ai_confidence.is_(None),
        Task.is_approved == False,  # noqa: E712
        func.length(Task.text) < min_length,
    ).order_by(Task.id.asc()).all()
    return tasks


def get_marked_tasks(db) -> list[Task]:
    """Найти задачи, уже помеченные тегом other_subject."""
    return db.query(Task).filter(
        Task.tags.any(OTHER_SUBJECT_TAG)
    ).order_by(Task.id.asc()).all()


def mark_task(task: Task, db) -> None:
    """Добавить тег other_subject к задаче."""
    tags = list(task.tags or [])
    if OTHER_SUBJECT_TAG not in tags:
        tags.append(OTHER_SUBJECT_TAG)
        task.tags = tags
        db.commit()


def main():
    parser = argparse.ArgumentParser(
        description="Очистка задач не по теме (другой предмет, мусорный текст)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--dry-run", action="store_true", default=False,
        help="Показать что будет помечено/удалено, не изменять БД"
    )
    parser.add_argument(
        "--mark-only", action="store_true", default=False,
        help="Только пометить задачи тегом 'other_subject', не удалять"
    )
    parser.add_argument(
        "--delete", action="store_true", default=False,
        help="Пометить тегом и удалить задачи с ai_confidence=0"
    )
    parser.add_argument(
        "--delete-marked", action="store_true", default=False,
        help="Удалить только уже помеченные задачи (тег 'other_subject')"
    )
    parser.add_argument(
        "--delete-short", action="store_true", default=False,
        help="Удалить задачи с ai_confidence IS NULL и коротким текстом (< --min-length символов)"
    )
    parser.add_argument(
        "--min-length", type=int, default=DEFAULT_MIN_LENGTH,
        help=f"Минимальная длина текста для --delete-short (по умолчанию: {DEFAULT_MIN_LENGTH})"
    )
    args = parser.parse_args()

    if not any([args.dry_run, args.mark_only, args.delete, args.delete_marked, args.delete_short]):
        parser.print_help()
        return

    db = SessionLocal()
    try:
        # ── Режим: удалить короткие неаннотированные задачи ──────────────────
        if args.delete_short:
            short_tasks = get_short_unannotated_tasks(db, min_length=args.min_length)
            logger.info(
                "Найдено %d задач с ai_confidence IS NULL и длиной текста < %d символов",
                len(short_tasks), args.min_length
            )
            if not short_tasks:
                logger.info("Нет коротких неаннотированных задач для удаления.")
            else:
                logger.info("Примеры задач:")
                for task in short_tasks[:10]:
                    logger.info(
                        "  id=%d | len=%d | text=%r",
                        task.id, len(task.text), task.text[:80]
                    )
                if len(short_tasks) > 10:
                    logger.info("  ... и ещё %d задач", len(short_tasks) - 10)

                if args.dry_run:
                    logger.info("DRY RUN — будет удалено: %d задач", len(short_tasks))
                else:
                    for task in short_tasks:
                        db.delete(task)
                    db.commit()
                    logger.info("✅ Удалено %d коротких задач.", len(short_tasks))

            # Итоговая статистика
            total = db.query(Task).count()
            approved = db.query(Task).filter(Task.is_approved == True).count()  # noqa: E712
            null_conf = db.query(Task).filter(Task.ai_confidence.is_(None)).count()
            print("\n" + "=" * 50)
            print("=== ИТОГО ===")
            print("=" * 50)
            print(f"Удалено коротких задач: {len(short_tasks) if not args.dry_run else 0}")
            print(f"\nВ БД сейчас:")
            print(f"  Всего задач:          {total}")
            print(f"  Одобренных:           {approved}")
            print(f"  Без аннотации (NULL): {null_conf}")
            print("=" * 50)
            return

        # ── Режим: удалить уже помеченные задачи ─────────────────────────────
        if args.delete_marked:
            marked = get_marked_tasks(db)
            logger.info("Найдено %d задач с тегом '%s'", len(marked), OTHER_SUBJECT_TAG)
            if not marked:
                logger.info("Нет задач для удаления.")
                return
            for task in marked:
                logger.info("  Удаляем id=%d | text=%s...", task.id, task.text[:60])
            if not args.dry_run:
                for task in marked:
                    db.delete(task)
                db.commit()
                logger.info("✅ Удалено %d задач.", len(marked))
            else:
                logger.info("DRY RUN — задачи не удалены.")
            return

        # ── Режим: пометить/удалить задачи с ai_confidence=0 ─────────────────
        unclassified = get_unclassified_tasks(db)
        logger.info(
            "Найдено %d задач с ai_confidence=0 (не классифицированы ИИ)",
            len(unclassified)
        )

        if not unclassified:
            logger.info("Нет задач для обработки.")
            # Показать уже помеченные
            marked = get_marked_tasks(db)
            if marked:
                logger.info("Уже помечено тегом '%s': %d задач", OTHER_SUBJECT_TAG, len(marked))
            return

        # Показать примеры
        logger.info("Примеры задач:")
        for task in unclassified[:5]:
            logger.info(
                "  id=%d | topic_id=%s | len=%d | text=%s...",
                task.id, task.topic_id, len(task.text), task.text[:80]
            )
        if len(unclassified) > 5:
            logger.info("  ... и ещё %d задач", len(unclassified) - 5)

        if args.dry_run:
            logger.info(
                "\nDRY RUN — будет помечено: %d, удалено: %d",
                len(unclassified), len(unclassified) if args.delete else 0
            )
            return

        # Пометить тегом
        logger.info("Помечаем %d задач тегом '%s'...", len(unclassified), OTHER_SUBJECT_TAG)
        for task in unclassified:
            mark_task(task, db)
        logger.info("✅ Помечено %d задач.", len(unclassified))

        # Удалить если --delete
        if args.delete:
            logger.info("Удаляем %d задач...", len(unclassified))
            for task in unclassified:
                db.delete(task)
            db.commit()
            logger.info("✅ Удалено %d задач.", len(unclassified))

        # Итоговая статистика
        total = db.query(Task).count()
        approved = db.query(Task).filter(Task.is_approved == True).count()  # noqa: E712
        remaining_marked = db.query(Task).filter(Task.tags.any(OTHER_SUBJECT_TAG)).count()

        print("\n" + "=" * 50)
        print("=== ИТОГО ===")
        print("=" * 50)
        print(f"Обработано задач:    {len(unclassified)}")
        print(f"Помечено тегом:      {len(unclassified)}")
        print(f"Удалено:             {len(unclassified) if args.delete else 0}")
        print(f"\nВ БД сейчас:")
        print(f"  Всего задач:       {total}")
        print(f"  Одобренных:        {approved}")
        print(f"  Помечено (other):  {remaining_marked}")
        print("=" * 50)

    finally:
        db.close()


if __name__ == "__main__":
    main()

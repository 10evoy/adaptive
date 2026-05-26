"""
Скрипт пакетной ИИ-разметки задач через YandexGPT.

Разметка включает: тему, сложность, навыки, уверенность ИИ.
Задачи без разметки (skills=[]) берутся из БД и обрабатываются последовательно
с задержкой между запросами (rate limiting).

Использование:
    # Разметить все неразмеченные задачи
    python scripts/annotate_tasks.py

    # Разметить первые 50 задач и автоматически одобрить уверенные (confidence >= 0.8)
    python scripts/annotate_tasks.py --limit 50 --approve-high-confidence

    # Разметить только задачи конкретной темы
    python scripts/annotate_tasks.py --topic-id 3

    # Перезаписать уже размеченные задачи
    python scripts/annotate_tasks.py --re-annotate --limit 10

    # Dry-run: показать что будет размечено, не вызывать API
    python scripts/annotate_tasks.py --limit 10 --dry-run

    # Задержка 2 секунды между запросами (по умолчанию 1.0)
    python scripts/annotate_tasks.py --delay 2.0
"""
import argparse
import logging
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import or_

from app.core.config import settings
from app.core.database import SessionLocal, Base, engine
from app.models.task import Task
from app.models.topic import Topic
from app.services.ai_chains import annotate_task

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)

# Создать таблицы если не существуют (на случай первого запуска)
Base.metadata.create_all(bind=engine)

# ─────────────────────────────────────────────────────────────────────────────
# Маппинг: ключ темы из промпта ИИ → русское название темы в БД
# Должен совпадать с TOPIC_NAME_MAP в import_tasks.py
# ─────────────────────────────────────────────────────────────────────────────
TOPIC_KEY_TO_NAME = {
    # Ключи из промпта ANNOTATION_PROMPT_TEMPLATE в ai_chains.py (все 15 тем)
    # 7 класс
    "tables_diagrams":         "Таблицы и диаграммы",
    "descriptive_statistics":  "Описательная статистика",
    "random_events":           "Случайные события",
    "enumeration":             "Перебор вариантов",
    # 8 класс
    "weighted_mean":           "Взвешенное среднее и меры центра",
    "sets_combinatorics":      "Множества и комбинаторика",
    "classical_probability":   "Классическая вероятность",
    "event_operations":        "Операции над событиями",
    "independent_events":      "Независимые события",
    # 9 класс
    "combinatorics":           "Комбинаторика",
    "probability_axioms":      "Аксиоматика и сложение вероятностей",
    "conditional_probability": "Условная вероятность",
    "random_variables":        "Случайные величины",
    "rv_characteristics":      "Числовые характеристики СВ",
    "statistics_analysis":     "Статистика и анализ данных",
    # Устаревшие ключи (обратная совместимость — на случай старых записей в БД)
    "probability_basics":      "Классическая вероятность",
    "probability_events":      "Операции над событиями",
    "statistics":              "Статистика и анализ данных",
}


def build_topic_name_to_id_map(db) -> dict[str, int]:
    """Загрузить все темы из БД и построить маппинг name → id."""
    topics = db.query(Topic).all()
    mapping = {t.name: t.id for t in topics}
    logger.info("Загружено %d тем из БД: %s", len(mapping), list(mapping.keys()))
    return mapping


def resolve_topic_id(ai_topic_key: str | None, topic_name_to_id: dict[str, int]) -> int | None:
    """
    Преобразовать ключ темы от ИИ в topic_id из БД.

    Args:
        ai_topic_key: ключ темы, возвращённый ИИ (e.g. "combinatorics"), или None
        topic_name_to_id: маппинг {название темы: id} из БД

    Returns:
        topic_id или None если тема не найдена или не определена
    """
    # ИИ вернул null — тема не определена (задача слишком короткая/неполная)
    if not ai_topic_key:
        return None

    # Сначала попробовать прямой маппинг ключа → русское название
    russian_name = TOPIC_KEY_TO_NAME.get(ai_topic_key)
    if russian_name:
        topic_id = topic_name_to_id.get(russian_name)
        if topic_id:
            return topic_id
        logger.warning(
            "Тема '%s' (ключ: '%s') не найдена в БД. Доступные темы: %s",
            russian_name, ai_topic_key, list(topic_name_to_id.keys())
        )
        return None

    # Попробовать найти по частичному совпадению (fallback)
    ai_topic_lower = ai_topic_key.lower()
    for name, tid in topic_name_to_id.items():
        if ai_topic_lower in name.lower() or name.lower() in ai_topic_lower:
            logger.info("Тема найдена по частичному совпадению: '%s' → '%s'", ai_topic_key, name)
            return tid

    logger.warning("Не удалось определить тему для ключа '%s'", ai_topic_key)
    return None


def get_tasks_to_annotate(
    db,
    limit: int | None = None,
    topic_id: int | None = None,
    re_annotate: bool = False,
    min_length: int = 50,
) -> list[Task]:
    """
    Получить задачи для разметки из БД.

    Args:
        db: сессия БД
        limit: максимальное количество задач
        topic_id: фильтр по теме (None = все темы)
        re_annotate: если True — включить уже размеченные задачи
        min_length: минимальная длина текста задачи (по умолчанию 50 символов)

    Returns:
        список задач для разметки
    """
    from sqlalchemy import func as sa_func
    query = db.query(Task)

    # Фильтр по минимальной длине текста (отсеять мусорные/обрезанные задачи)
    query = query.filter(sa_func.length(Task.text) >= min_length)

    # Фильтр по теме
    if topic_id is not None:
        query = query.filter(Task.topic_id == topic_id)

    # Фильтр: только неразмеченные (если не --re-annotate)
    if not re_annotate:
        # Задачи без навыков ИЛИ без оценки уверенности ИИ
        query = query.filter(
            or_(
                Task.skills == [],
                Task.skills == None,  # noqa: E711
                Task.ai_confidence == None,  # noqa: E711
            )
        )
        # При обычном режиме — только неодобренные
        query = query.filter(Task.is_approved == False)  # noqa: E712
    # При --re-annotate: включаем все задачи (в т.ч. уже одобренные)

    # Сортировка: сначала задачи без темы (им нужна разметка больше всего)
    query = query.order_by(Task.topic_id.asc().nullsfirst(), Task.id.asc())

    if limit:
        query = query.limit(limit)

    return query.all()


def annotate_single_task(
    task: Task,
    topic_name_to_id: dict[str, int],
    approve_high_confidence: bool,
    confidence_threshold: float,
    db,
) -> dict:
    """
    Разметить одну задачу через YandexGPT и сохранить результат в БД.

    Returns:
        {"status": "annotated"|"approved"|"needs_review"|"error", "details": str}
    """
    try:
        result = annotate_task(task.text)
    except Exception as e:
        logger.error("Ошибка разметки задачи id=%d: %s", task.id, e)
        return {"status": "error", "details": str(e)}

    # Пропустить задачи с нулевой уверенностью (текст слишком короткий/неполный)
    confidence = result.get("confidence", 0.0)
    if confidence == 0.0 and not result.get("topic"):
        logger.warning(
            "Задача id=%d пропущена: ИИ не смог определить тему (текст: '%s...'). "
            "Сохраняем ai_confidence=0 для аудита.",
            task.id, task.text[:50]
        )
        task.ai_confidence = 0.0
        task.ai_raw_response = result.get("raw_response", "")
        db.commit()
        return {"status": "skipped", "details": "confidence=0, topic=null"}

    # Определить topic_id
    ai_topic_key = result.get("topic", "")
    resolved_topic_id = resolve_topic_id(ai_topic_key, topic_name_to_id)

    # Обновить задачу в БД
    task.skills = result.get("skills", [])
    task.difficulty = result.get("difficulty", task.difficulty)
    task.ai_confidence = result.get("confidence", 0.0)
    task.ai_raw_response = result.get("raw_response", "")

    # Обновить тему только если ИИ определил её и у задачи нет темы
    if resolved_topic_id and not task.topic_id:
        task.topic_id = resolved_topic_id
        logger.debug("Задача id=%d: тема определена как '%s' (id=%d)", task.id, ai_topic_key, resolved_topic_id)
    elif resolved_topic_id and task.topic_id != resolved_topic_id:
        logger.info(
            "Задача id=%d: ИИ предлагает тему id=%d, но уже привязана к id=%d. Оставляем текущую.",
            task.id, resolved_topic_id, task.topic_id
        )

    # Автоматическое одобрение при высокой уверенности
    confidence = result.get("confidence", 0.0)
    needs_review = result.get("needs_review", True)

    if approve_high_confidence and confidence >= confidence_threshold and not needs_review:
        task.is_approved = True
        db.commit()
        logger.info(
            "✅ Задача id=%d автоодобрена (confidence=%.2f, topic=%s, difficulty=%d, skills=%s)",
            task.id, confidence, ai_topic_key, task.difficulty or 0, task.skills
        )
        return {"status": "approved", "details": f"confidence={confidence:.2f}"}
    else:
        db.commit()
        logger.info(
            "⚠️  Задача id=%d размечена, требует проверки (confidence=%.2f, topic=%s, difficulty=%d)",
            task.id, confidence, ai_topic_key, task.difficulty or 0
        )
        return {"status": "needs_review", "details": f"confidence={confidence:.2f}"}


def print_summary(stats: dict, db):
    """Вывести итоговую статистику."""
    print("\n" + "=" * 50)
    print("=== ИТОГО ===")
    print("=" * 50)
    print(f"Размечено:          {stats['annotated'] + stats['approved']}")
    print(f"  Автоодобрено:     {stats['approved']}  (confidence >= {stats['threshold']:.1f})")
    print(f"  Требуют проверки: {stats['annotated']}  (confidence < {stats['threshold']:.1f})")
    print(f"Ошибок API:         {stats['errors']}")
    print(f"Пропущено (dry-run):{stats['skipped']}")
    print(f"Время выполнения:   {stats['elapsed']:.1f} сек")

    # Статистика БД
    total_tasks = db.query(Task).count()
    approved_tasks = db.query(Task).filter(Task.is_approved == True).count()  # noqa: E712
    annotated_tasks = db.query(Task).filter(Task.ai_confidence != None).count()  # noqa: E711
    unannotated_tasks = db.query(Task).filter(  # noqa: E711
        or_(Task.skills == [], Task.skills == None, Task.ai_confidence == None)
    ).count()

    print("\nВ БД сейчас:")
    print(f"  Всего задач:         {total_tasks}")
    print(f"  Одобренных:          {approved_tasks}")
    print(f"  Размеченных (ИИ):    {annotated_tasks}")
    print(f"  Ожидают разметки:    {unannotated_tasks}")
    print("=" * 50)


def main():
    parser = argparse.ArgumentParser(
        description="Пакетная ИИ-разметка задач через YandexGPT",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--limit", type=int, default=None,
        help="Максимальное количество задач для разметки (по умолчанию: все)"
    )
    parser.add_argument(
        "--topic-id", type=int, default=None,
        help="Разметить только задачи конкретной темы (по умолчанию: все темы)"
    )
    parser.add_argument(
        "--approve-high-confidence", action="store_true", default=False,
        help=f"Автоматически одобрять задачи с confidence >= {settings.AI_CONFIDENCE_THRESHOLD}"
    )
    parser.add_argument(
        "--delay", type=float, default=1.0,
        help="Задержка в секундах между запросами к API (по умолчанию: 1.0)"
    )
    parser.add_argument(
        "--re-annotate", action="store_true", default=False,
        help="Перезаписать разметку уже размеченных задач"
    )
    parser.add_argument(
        "--dry-run", action="store_true", default=False,
        help="Показать что будет размечено, не вызывать API"
    )
    parser.add_argument(
        "--min-length", type=int, default=50,
        help="Минимальная длина текста задачи в символах (по умолчанию: 50). "
             "Задачи с более коротким текстом пропускаются как мусорные."
    )
    args = parser.parse_args()

    # Проверить наличие API-ключа
    if not settings.YANDEX_API_KEY and not args.dry_run:
        logger.error(
            "YANDEX_API_KEY не задан в .env! "
            "Установите переменную или используйте --dry-run для тестирования."
        )
        sys.exit(1)

    logger.info("=" * 50)
    logger.info("Запуск пакетной ИИ-разметки задач")
    logger.info("  limit=%s, topic_id=%s, approve_high_confidence=%s",
                args.limit, args.topic_id, args.approve_high_confidence)
    logger.info("  delay=%.1f сек, re_annotate=%s, dry_run=%s",
                args.delay, args.re_annotate, args.dry_run)
    logger.info("  min_length=%d символов, порог автоодобрения: %.2f",
                args.min_length, settings.AI_CONFIDENCE_THRESHOLD)
    logger.info("=" * 50)

    db = SessionLocal()
    stats = {
        "annotated": 0,
        "approved": 0,
        "errors": 0,
        "skipped": 0,
        "threshold": settings.AI_CONFIDENCE_THRESHOLD,
        "elapsed": 0.0,
    }
    start_time = time.time()

    try:
        # Загрузить маппинг тем из БД
        topic_name_to_id = build_topic_name_to_id_map(db)
        if not topic_name_to_id:
            logger.warning(
                "В БД нет тем! Запустите сначала: python scripts/seed_data.py\n"
                "Разметка продолжится, но topic_id не будет определён."
            )

        # Получить задачи для разметки
        tasks = get_tasks_to_annotate(
            db,
            limit=args.limit,
            topic_id=args.topic_id,
            re_annotate=args.re_annotate,
            min_length=args.min_length,
        )

        if not tasks:
            logger.info("Нет задач для разметки. Все задачи уже размечены или одобрены.")
            logger.info("Используйте --re-annotate для перезаписи разметки.")
            return

        logger.info("Найдено %d задач для разметки", len(tasks))

        if args.dry_run:
            logger.info("DRY RUN — API не вызывается. Примеры задач:")
            for i, task in enumerate(tasks[:5]):
                logger.info(
                    "  [%d] id=%d | topic_id=%s | difficulty=%s | text=%s...",
                    i + 1, task.id, task.topic_id, task.difficulty,
                    task.text[:80].replace("\n", " ")
                )
            if len(tasks) > 5:
                logger.info("  ... и ещё %d задач", len(tasks) - 5)
            stats["skipped"] = len(tasks)
            stats["elapsed"] = time.time() - start_time
            print_summary(stats, db)
            return

        # Основной цикл разметки
        for i, task in enumerate(tasks, 1):
            logger.info(
                "[%d/%d] Разметка задачи id=%d (text=%s...)",
                i, len(tasks), task.id,
                task.text[:60].replace("\n", " ")
            )

            result = annotate_single_task(
                task=task,
                topic_name_to_id=topic_name_to_id,
                approve_high_confidence=args.approve_high_confidence,
                confidence_threshold=settings.AI_CONFIDENCE_THRESHOLD,
                db=db,
            )

            if result["status"] == "error":
                stats["errors"] += 1
            elif result["status"] == "approved":
                stats["approved"] += 1
            elif result["status"] == "skipped":
                stats["skipped"] += 1
            else:
                stats["annotated"] += 1

            # Rate limiting: задержка между запросами
            if i < len(tasks):
                time.sleep(args.delay)

    except KeyboardInterrupt:
        logger.info("\nПрерывание пользователем. Прогресс сохранён.")
    finally:
        stats["elapsed"] = time.time() - start_time
        print_summary(stats, db)
        db.close()


if __name__ == "__main__":
    main()

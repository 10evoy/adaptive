"""
API-эндпоинты для управления задачами и ИИ-разметкой.
"""
import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.task import Task
from app.models.topic import Topic
from app.api.schemas import (
    TaskCreate, TaskUpdate, TaskResponse,
    AnnotationResult, ApproveAnnotation
)
from app.services.ai_chains import annotate_task

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tasks", tags=["Задачи"])

# Словарь для хранения результатов разметки до подтверждения учителем
# В продакшне — Redis или отдельная таблица pending_annotations
_pending_annotations: dict[int, dict] = {}


@router.post("/", response_model=TaskResponse, status_code=status.HTTP_201_CREATED,
             summary="Добавить задачу")
def create_task(task_data: TaskCreate, db: Session = Depends(get_db)):
    """
    Добавить новую задачу в базу знаний.
    Разметка (тема, сложность, навыки) выполняется отдельно через /annotate.
    """
    # Проверить topic_id если указан
    if task_data.topic_id:
        topic = db.query(Topic).filter(Topic.id == task_data.topic_id).first()
        if not topic:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Тема с id={task_data.topic_id} не найдена"
            )

    task = Task(**task_data.model_dump())
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


@router.get("/", response_model=List[TaskResponse], summary="Список задач")
def list_tasks(
    topic_id: Optional[int] = None,
    difficulty: Optional[int] = None,
    approved_only: bool = False,
    db: Session = Depends(get_db)
):
    """
    Получить список задач с фильтрацией по теме, сложности и статусу одобрения.
    """
    query = db.query(Task)
    if topic_id is not None:
        query = query.filter(Task.topic_id == topic_id)
    if difficulty is not None:
        query = query.filter(Task.difficulty == difficulty)
    if approved_only:
        query = query.filter(Task.is_approved == True)
    return query.all()


@router.get("/{task_id}", response_model=TaskResponse, summary="Получить задачу по ID")
def get_task(task_id: int, db: Session = Depends(get_db)):
    """Получить одну задачу по её ID."""
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Задача с id={task_id} не найдена"
        )
    return task


@router.patch("/{task_id}", response_model=TaskResponse, summary="Обновить задачу")
def update_task(task_id: int, task_data: TaskUpdate, db: Session = Depends(get_db)):
    """Частично обновить задачу."""
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Задача с id={task_id} не найдена"
        )
    update_data = task_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(task, field, value)
    db.commit()
    db.refresh(task)
    return task


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Удалить задачу")
def delete_task(task_id: int, db: Session = Depends(get_db)):
    """Удалить задачу."""
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Задача с id={task_id} не найдена"
        )
    db.delete(task)
    db.commit()


# ─────────────────────────────────────────────────────────────────────────────
# ИИ-разметка (Human-in-the-loop)
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/{task_id}/annotate", response_model=AnnotationResult,
             summary="Запустить ИИ-разметку задачи")
def annotate(task_id: int, db: Session = Depends(get_db)):
    """
    Запустить ИИ-разметку задачи через YandexGPT.

    ИИ определяет тему, сложность и навыки.
    Результат НЕ сохраняется автоматически — требует подтверждения учителя
    через POST /tasks/{task_id}/approve (human-in-the-loop).

    Если confidence < AI_CONFIDENCE_THRESHOLD (по умолчанию 0.8),
    поле needs_review=True сигнализирует учителю о необходимости проверки.
    """
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Задача с id={task_id} не найдена"
        )

    try:
        result = annotate_task(task.text)
    except RuntimeError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"YandexGPT API недоступен: {e}"
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Не удалось распарсить ответ ИИ: {e}"
        )

    # Сохранить сырой ответ для аудита (но не применять разметку)
    task.ai_raw_response = result.get("raw_response")
    task.ai_confidence = result.get("confidence")
    db.commit()

    # Сохранить pending-результат для последующего подтверждения
    _pending_annotations[task_id] = result

    needs_review = result.get("needs_review", True)
    message = (
        "⚠️ Уверенность ИИ низкая — требуется проверка учителя перед сохранением."
        if needs_review
        else "✅ Разметка выполнена. Подтвердите через POST /tasks/{id}/approve."
    )

    return AnnotationResult(
        task_id=task_id,
        topic=result["topic"],
        difficulty=result["difficulty"],
        skills=result["skills"],
        confidence=result["confidence"],
        reasoning=result.get("reasoning", ""),
        needs_review=needs_review,
        message=message,
    )


@router.post("/{task_id}/approve", response_model=TaskResponse,
             summary="Подтвердить разметку задачи (учитель)")
def approve_annotation(
    task_id: int,
    corrections: ApproveAnnotation,
    db: Session = Depends(get_db)
):
    """
    Учитель подтверждает (или корректирует) ИИ-разметку задачи.

    Если передать corrections — они перезапишут результат ИИ.
    После подтверждения задача помечается как is_approved=True.
    """
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Задача с id={task_id} не найдена"
        )

    pending = _pending_annotations.get(task_id)
    if not pending:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нет ожидающей разметки для этой задачи. Сначала запустите /annotate."
        )

    # Применить результат ИИ (с возможными корректировками учителя)
    topic_name = pending["topic"]

    # Найти тему по имени в БД
    topic = db.query(Topic).filter(Topic.name == topic_name).first()
    if topic:
        task.topic_id = topic.id

    task.difficulty = corrections.difficulty or pending["difficulty"]
    task.skills = corrections.skills or pending["skills"]
    task.is_approved = True

    # Если учитель указал topic_id явно — использовать его
    if corrections.topic_id:
        task.topic_id = corrections.topic_id

    db.commit()
    db.refresh(task)

    # Очистить pending
    _pending_annotations.pop(task_id, None)

    logger.info("Задача id=%d одобрена учителем. topic_id=%s, difficulty=%d",
                task_id, task.topic_id, task.difficulty)
    return task


@router.get("/pending/review", response_model=List[int],
            summary="Список задач, ожидающих проверки учителем")
def list_pending_review():
    """
    Вернуть список ID задач, у которых есть ожидающая разметка
    (после /annotate, до /approve).
    """
    return list(_pending_annotations.keys())

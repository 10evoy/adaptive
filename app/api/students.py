"""
API-эндпоинты для управления профилями учеников.
Фаза 2: Профили учеников + Байесовское обновление навыков.
"""
import logging
import random
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.student import Student, ABGroup
from app.models.task import Task
from app.models.answer import Answer
from app.models.metric import Metric
from app.models.topic import Topic
from app.api.schemas import (
    StudentCreate, StudentUpdate, StudentResponse,
    SkillsUpdate,
    AnswerSubmit, AnswerResponse, AnswerEvaluationResult,
)
from app.services.skill_updater import update_student_skills
from app.services.ai_chains import evaluate_answer
from app.core.config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/students", tags=["Ученики"])


# ─────────────────────────────────────────────────────────────────────────────
# CRUD профилей
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/", response_model=StudentResponse, status_code=status.HTTP_201_CREATED,
             summary="Создать профиль ученика")
def create_student(student_data: StudentCreate, db: Session = Depends(get_db)):
    """
    Создать анонимный профиль ученика.
    Если group не указана — назначается случайно (A или B) для A/B-теста.
    """
    # Проверить уникальность хеша
    existing = db.query(Student).filter(Student.anon_hash == student_data.anon_hash).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ученик с таким anon_hash уже существует (id={existing.id})"
        )

    # Случайное назначение группы A/B если не указано
    group = ABGroup.A
    if student_data.group:
        try:
            group = ABGroup(student_data.group.upper())
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Поле group должно быть 'A' или 'B'"
            )
    else:
        group = random.choice([ABGroup.A, ABGroup.B])

    student = Student(
        anon_hash=student_data.anon_hash,
        first_name=student_data.first_name,
        last_name=student_data.last_name,
        grade=student_data.grade,
        school=student_data.school,
        # initial_skills_vector — задаётся учителем, не меняется
        initial_skills_vector=student_data.initial_skills_vector,
        # skills_vector — стартует с тех же значений, затем обновляется BKT
        skills_vector=dict(student_data.initial_skills_vector),
        group=group,
        current_topic_id=student_data.current_topic_id,
    )
    db.add(student)
    db.commit()
    db.refresh(student)
    logger.info("Создан ученик id=%d, group=%s", student.id, student.group)
    return student


@router.get("/", response_model=List[StudentResponse], summary="Список учеников")
def list_students(group: str = None, db: Session = Depends(get_db)):
    """Получить список всех учеников, опционально отфильтрованных по группе A/B."""
    query = db.query(Student)
    if group:
        try:
            ab_group = ABGroup(group.upper())
            query = query.filter(Student.group == ab_group)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Параметр group должен быть 'A' или 'B'"
            )
    return query.all()


@router.get("/{student_id}", response_model=StudentResponse,
            summary="Получить профиль ученика")
def get_student(student_id: int, db: Session = Depends(get_db)):
    """Получить профиль ученика по ID."""
    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ученик с id={student_id} не найден"
        )
    return student


@router.patch("/{student_id}", response_model=StudentResponse,
              summary="Обновить профиль ученика (учитель)")
def update_student(
    student_id: int,
    student_data: StudentUpdate,
    db: Session = Depends(get_db)
):
    """
    Учитель обновляет персональные данные ученика:
    имя, фамилию, класс, школу, текущую тему.
    """
    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ученик с id={student_id} не найден"
        )

    update_data = student_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(student, field, value)

    db.commit()
    db.refresh(student)

    logger.info("Обновлён профиль ученика id=%d: %s", student_id, list(update_data.keys()))
    return student


@router.patch("/{student_id}/skills", response_model=StudentResponse,
              summary="Ручная корректировка навыков (учитель)")
def update_skills_manual(
    student_id: int,
    skills_data: SkillsUpdate,
    db: Session = Depends(get_db)
):
    """
    Учитель вручную корректирует вектор навыков ученика (human-in-the-loop).
    Все значения должны быть в диапазоне 0.0–1.0.
    """
    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ученик с id={student_id} не найден"
        )

    # Валидация значений
    for skill, value in skills_data.skills_vector.items():
        if not (0.0 <= value <= 1.0):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Значение навыка '{skill}' должно быть от 0.0 до 1.0, получено {value}"
            )

    student.skills_vector = skills_data.skills_vector
    db.commit()
    db.refresh(student)

    logger.info(
        "Учитель скорректировал навыки ученика id=%d. Причина: %s",
        student_id, skills_data.reason or "не указана"
    )
    return student


# ─────────────────────────────────────────────────────────────────────────────
# Ответы учеников + обновление навыков
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/{student_id}/answer", response_model=AnswerEvaluationResult,
             summary="Принять ответ ученика и обновить навыки")
def submit_answer(
    student_id: int,
    answer_data: AnswerSubmit,
    db: Session = Depends(get_db)
):
    """
    Принять ответ ученика на задачу.

    Workflow:
    1. ИИ (YandexGPT) оценивает ответ
    2. Байесовское обновление вектора навыков
    3. Сохранение ответа и новых навыков в БД
    4. Если confidence ИИ < порога → needs_teacher_review=True
    """
    # Проверить существование ученика и задачи
    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ученик с id={student_id} не найден"
        )

    task = db.query(Task).filter(Task.id == answer_data.task_id).first()
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Задача с id={answer_data.task_id} не найдена"
        )

    if not task.is_approved:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Задача ещё не одобрена учителем. Нельзя использовать неодобренные задачи."
        )

    # Оценить ответ через ИИ
    try:
        evaluation = evaluate_answer(
            task_text=task.text,
            correct_answer=task.answer or "",
            student_answer=answer_data.answer_text,
        )
    except (RuntimeError, ValueError) as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Ошибка ИИ-оценки: {e}"
        )

    is_correct = evaluation["is_correct"]

    # Байесовское обновление навыков по теме задачи
    # BKT работает на уровне тем: ключ в skills_vector = имя темы
    topic = db.query(Topic).filter(Topic.id == task.topic_id).first()
    topic_name_list = [topic.name] if topic else (task.skills or [])
    updated_skills, deltas = update_student_skills(
        skills_vector=student.skills_vector or {},
        skill_names=topic_name_list,
        is_correct=is_correct,
        difficulty=task.difficulty,
    )

    # Вычислить суммарный delta (среднее по всем навыкам)
    avg_delta = sum(deltas.values()) / len(deltas) if deltas else 0.0

    # Сохранить ответ в БД
    answer = Answer(
        student_id=student_id,
        task_id=answer_data.task_id,
        answer_text=answer_data.answer_text,
        is_correct=is_correct,
        mastery_delta=avg_delta,
        ai_evaluation=evaluation["evaluation"],
        ai_confidence=evaluation["confidence"],
    )
    db.add(answer)

    # Обновить вектор навыков ученика
    student.skills_vector = updated_skills
    db.commit()
    db.refresh(answer)

    # Записать метрику для A/B-теста
    metric = Metric(
        student_id=student_id,
        metric_name="answer_correct",
        value=1.0 if is_correct else 0.0,
        topic_id=task.topic_id,
    )
    db.add(metric)
    db.commit()

    needs_review = evaluation.get("needs_review", False)
    message = (
        f"✅ Правильно! {evaluation['evaluation']}"
        if is_correct
        else f"❌ Неправильно. {evaluation['evaluation']} Подсказка: {evaluation['hint']}"
    )
    if needs_review:
        message += " ⚠️ Требуется проверка учителем."

    logger.info(
        "Ответ ученика id=%d на задачу id=%d: correct=%s, delta=%.3f",
        student_id, answer_data.task_id, is_correct, avg_delta
    )

    return AnswerEvaluationResult(
        answer_id=answer.id,
        is_correct=is_correct,
        mastery_delta=avg_delta,
        updated_skills=updated_skills,
        ai_evaluation=evaluation["evaluation"],
        needs_teacher_review=needs_review,
        message=message,
    )


@router.get("/{student_id}/answers", response_model=List[AnswerResponse],
            summary="История ответов ученика")
def get_answers(student_id: int, db: Session = Depends(get_db)):
    """Получить историю всех ответов ученика."""
    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ученик с id={student_id} не найден"
        )
    return db.query(Answer).filter(Answer.student_id == student_id).all()

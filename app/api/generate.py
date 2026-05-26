"""
API-эндпоинт для адаптивного подбора задач.
Фаза 3: Adaptive Task Generator.
"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.student import Student, ABGroup
from app.models.task import Task
from app.models.topic import Topic
from app.api.schemas import GeneratedTasksResponse, TaskResponse
from app.services.skill_updater import get_weakest_skills, is_topic_mastered

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/generate", tags=["Адаптивный генератор"])


def _get_next_topic(student: Student, db: Session) -> Optional[Topic]:
    """
    Определить следующую тему для ученика на основе:
    1. Текущей темы ученика
    2. Вектора навыков (mastery)
    3. Графа зависимостей тем (prerequisites)

    Логика:
    - Если текущая тема освоена (avg mastery >= 0.8) → перейти к следующей
    - Иначе → остаться на текущей теме
    - Для группы B (контрольная) → строго линейный порядок
    """
    all_topics = db.query(Topic).order_by(Topic.order_index).all()
    if not all_topics:
        return None

    skills = student.skills_vector or {}

    # Группа B: строго линейный порядок (без адаптации)
    if student.group == ABGroup.B:
        current_topic = db.query(Topic).filter(
            Topic.id == student.current_topic_id
        ).first() if student.current_topic_id else all_topics[0]

        if not current_topic:
            return all_topics[0]

        # Проверить, освоена ли текущая тема
        topic_skills = _get_topic_skills(current_topic, db)
        if is_topic_mastered(skills, topic_skills):
            # Перейти к следующей теме по порядку
            next_topics = [t for t in all_topics if t.order_index > current_topic.order_index]
            return next_topics[0] if next_topics else current_topic
        return current_topic

    # Группа A: адаптивный выбор (с учётом mastery)
    # Найти все доступные темы (prerequisites выполнены И есть одобренные задачи)
    available_topics = []
    for topic in all_topics:
        if _prerequisites_met(topic, skills, db):
            # Проверить наличие одобренных задач
            from app.models.task import Task as TaskModel
            has_tasks = db.query(TaskModel).filter(
                TaskModel.topic_id == topic.id,
                TaskModel.is_approved == True
            ).first() is not None
            if has_tasks:
                available_topics.append(topic)

    if not available_topics:
        # Нет тем с задачами — вернуть первую доступную тему
        for topic in all_topics:
            if _prerequisites_met(topic, skills, db):
                return topic
        return all_topics[0]

    # Выбрать тему с наименьшим средним mastery среди доступных
    def avg_mastery_for_topic(topic: Topic) -> float:
        topic_skills = _get_topic_skills(topic, db)
        if not topic_skills:
            return 0.0
        return sum(skills.get(s, 0.0) for s in topic_skills) / len(topic_skills)

    # Отфильтровать уже освоенные темы
    not_mastered = [
        t for t in available_topics
        if not is_topic_mastered(skills, _get_topic_skills(t, db))
    ]

    if not not_mastered:
        # Все доступные темы освоены — вернуть последнюю с задачами
        return available_topics[-1]

    # Выбрать тему с наименьшим mastery (наиболее слабую)
    return min(not_mastered, key=avg_mastery_for_topic)


def _prerequisites_met(topic: Topic, skills: dict, db: Session) -> bool:
    """Проверить, выполнены ли все предпосылки для темы."""
    if not topic.prerequisite_ids:
        return True

    for prereq_id in topic.prerequisite_ids:
        prereq_topic = db.query(Topic).filter(Topic.id == prereq_id).first()
        if not prereq_topic:
            continue
        prereq_skills = _get_topic_skills(prereq_topic, db)
        if not is_topic_mastered(skills, prereq_skills):
            return False
    return True


def _get_topic_skills(topic: Topic, db: Session) -> List[str]:
    """
    Вернуть список «навыков» для темы.

    BKT работает на уровне тем: ключом в skills_vector является имя темы.
    Возвращаем список из одного элемента — имени темы.
    """
    return [topic.name]


def _select_tasks_for_student(
    student: Student,
    topic: Topic,
    db: Session,
    count: int = 5,
) -> List[Task]:
    """
    Подобрать задачи для ученика с учётом его уровня.

    Алгоритм:
    1. Получить все одобренные задачи по теме
    2. Определить целевую сложность на основе среднего mastery
    3. Выбрать задачи близкой сложности (±1 от целевой)
    4. Приоритизировать задачи по слабым навыкам
    """
    skills = student.skills_vector or {}

    # Получить все одобренные задачи по теме
    all_tasks = db.query(Task).filter(
        Task.topic_id == topic.id,
        Task.is_approved == True,
    ).all()

    if not all_tasks:
        return []

    # Определить целевую сложность
    topic_skills = _get_topic_skills(topic, db)
    if topic_skills:
        avg_mastery = sum(skills.get(s, 0.0) for s in topic_skills) / len(topic_skills)
    else:
        avg_mastery = 0.3

    # mastery 0.0–0.3 → difficulty 1-2, 0.3–0.6 → 2-3, 0.6–0.8 → 3-4, 0.8+ → 4-5
    if avg_mastery < 0.3:
        target_difficulty = 1
    elif avg_mastery < 0.6:
        target_difficulty = 2
    elif avg_mastery < 0.8:
        target_difficulty = 3
    else:
        target_difficulty = 4

    # Найти слабые навыки для приоритизации
    weak_skills = set(get_weakest_skills(skills, top_n=3))

    # Сортировать задачи: сначала по близости к целевой сложности,
    # затем приоритизировать задачи с слабыми навыками
    def task_score(task: Task) -> tuple:
        difficulty_diff = abs((task.difficulty or 3) - target_difficulty)
        has_weak_skill = any(s in weak_skills for s in (task.skills or []))
        return (difficulty_diff, 0 if has_weak_skill else 1)

    sorted_tasks = sorted(all_tasks, key=task_score)
    return sorted_tasks[:count]


@router.get("/{student_id}", response_model=GeneratedTasksResponse,
            summary="Адаптивный подбор задач для ученика")
def generate_tasks(
    student_id: int,
    count: int = 5,
    db: Session = Depends(get_db)
):
    """
    Адаптивно подобрать задачи для ученика.

    Алгоритм:
    1. Определить текущую тему (с учётом mastery и графа зависимостей)
    2. Подобрать задачи подходящей сложности
    3. Приоритизировать задачи по слабым навыкам

    Группа A (адаптивная): выбирает тему с наименьшим mastery среди доступных.
    Группа B (контрольная): строго линейный порядок тем.

    Результат требует одобрения учителя перед выдачей ученику (human-in-the-loop).
    """
    if count < 1 or count > 20:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Параметр count должен быть от 1 до 20"
        )

    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ученик с id={student_id} не найден"
        )

    # Определить следующую тему
    topic = _get_next_topic(student, db)
    if not topic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Нет доступных тем. Добавьте темы через POST /api/v1/topics/"
        )

    # Обновить текущую тему ученика
    student.current_topic_id = topic.id
    db.commit()

    # Подобрать задачи
    tasks = _select_tasks_for_student(student, topic, db, count=count)

    if not tasks:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Нет одобренных задач для темы '{topic.name}'. "
                   f"Добавьте задачи через POST /api/v1/tasks/ и одобрите их."
        )

    skills = student.skills_vector or {}
    topic_skills = _get_topic_skills(topic, db)
    avg_mastery = (
        sum(skills.get(s, 0.0) for s in topic_skills) / len(topic_skills)
        if topic_skills else 0.0
    )

    message = (
        f"Подобрано {len(tasks)} задач по теме '{topic.name}' "
        f"(группа {student.group.value}, средний mastery={avg_mastery:.0%}). "
        f"Требуется одобрение учителя перед выдачей."
    )

    logger.info(
        "Генерация задач: student_id=%d, topic='%s', group=%s, tasks=%d",
        student_id, topic.name, student.group, len(tasks)
    )

    return GeneratedTasksResponse(
        student_id=student_id,
        topic_id=topic.id,
        topic_name=topic.name,
        tasks=[TaskResponse.model_validate(t) for t in tasks],
        message=message,
    )

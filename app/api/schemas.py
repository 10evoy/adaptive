"""
Pydantic-схемы для валидации запросов и ответов API.
"""
from typing import List, Optional, Dict
from pydantic import BaseModel, ConfigDict, Field


# ─────────────────────────────────────────────────────────────────────────────
# Темы (Topics)
# ─────────────────────────────────────────────────────────────────────────────

class TopicCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=255, example="Комбинаторика")
    description: Optional[str] = Field(None, example="Перестановки, сочетания, размещения")
    grade: int = Field(..., ge=7, le=9, example=7)
    prerequisite_ids: List[int] = Field(default=[], example=[])
    order_index: int = Field(default=0, ge=0, example=1)


class TopicUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=255)
    description: Optional[str] = None
    grade: Optional[int] = Field(None, ge=7, le=9)
    prerequisite_ids: Optional[List[int]] = None
    order_index: Optional[int] = Field(None, ge=0)


class TopicResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str]
    grade: int
    prerequisite_ids: List[int]
    order_index: int


# ─────────────────────────────────────────────────────────────────────────────
# Задачи (Tasks)
# ─────────────────────────────────────────────────────────────────────────────

class TaskCreate(BaseModel):
    text: str = Field(..., min_length=10, example="Сколько способов выбрать 3 карты из 52?")
    answer: Optional[str] = Field(None, example="C(52,3) = 22100")
    solution: Optional[str] = Field(None, example="Используем формулу сочетаний...")
    topic_id: Optional[int] = Field(None, example=1)
    difficulty: Optional[int] = Field(None, ge=1, le=5, example=2)
    skills: List[str] = Field(default=[], example=["применение формулы сочетаний"])
    tags: List[str] = Field(default=[], example=["карты", "комбинаторика"])


class TaskUpdate(BaseModel):
    text: Optional[str] = Field(None, min_length=10)
    answer: Optional[str] = None
    solution: Optional[str] = None
    topic_id: Optional[int] = None
    difficulty: Optional[int] = Field(None, ge=1, le=5)
    skills: Optional[List[str]] = None
    tags: Optional[List[str]] = None


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    text: str
    answer: Optional[str]
    solution: Optional[str]
    topic_id: Optional[int]
    difficulty: Optional[int]
    skills: List[str]
    tags: List[str]
    is_approved: bool
    ai_confidence: Optional[float]


class AnnotationResult(BaseModel):
    """Результат ИИ-разметки задачи (до подтверждения учителем)."""
    task_id: int
    topic: str
    difficulty: int
    skills: List[str]
    confidence: float
    reasoning: str
    needs_review: bool
    message: str


class ApproveAnnotation(BaseModel):
    """Тело запроса для подтверждения/корректировки разметки учителем."""
    topic_id: Optional[int] = Field(None, description="Скорректированная тема (если нужно)")
    difficulty: Optional[int] = Field(None, ge=1, le=5, description="Скорректированная сложность")
    skills: Optional[List[str]] = Field(None, description="Скорректированные навыки")


# ─────────────────────────────────────────────────────────────────────────────
# Ученики (Students)
# ─────────────────────────────────────────────────────────────────────────────

class StudentCreate(BaseModel):
    anon_hash: str = Field(..., min_length=8, max_length=64,
                           example="a3f9b2c1d4e5f6a7b8c9d0e1f2a3b4c5")
    first_name: Optional[str] = Field(None, max_length=100, example="Иван")
    last_name: Optional[str] = Field(None, max_length=100, example="Иванов")
    grade: Optional[int] = Field(None, ge=7, le=9, example=8,
                                 description="Класс ученика (7, 8 или 9)")
    school: Optional[str] = Field(None, max_length=255, example="МБОУ СОШ №1")
    initial_skills_vector: Dict[str, float] = Field(
        default={},
        description="Начальный уровень навыков, задаётся учителем при создании профиля",
        example={"комбинаторика": 0.4, "основы_вероятности": 0.2}
    )
    group: Optional[str] = Field(None, example="A",
                                 description="A или B для A/B-теста. Если не указано — назначается случайно.")
    current_topic_id: Optional[int] = Field(None, example=1)


class StudentUpdate(BaseModel):
    """Обновление профиля ученика учителем."""
    first_name: Optional[str] = Field(None, max_length=100)
    last_name: Optional[str] = Field(None, max_length=100)
    grade: Optional[int] = Field(None, ge=7, le=9)
    school: Optional[str] = Field(None, max_length=255)
    current_topic_id: Optional[int] = None


class StudentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    anon_hash: str
    first_name: Optional[str]
    last_name: Optional[str]
    grade: Optional[int]
    school: Optional[str]
    initial_skills_vector: Dict[str, float]
    skills_vector: Dict[str, float]
    group: str
    current_topic_id: Optional[int]


class SkillsUpdate(BaseModel):
    """Ручная корректировка навыков учителем (human-in-the-loop)."""
    skills_vector: Dict[str, float] = Field(
        ...,
        example={"Комбинаторика": 0.7, "Основы вероятности": 0.5}
    )
    reason: Optional[str] = Field(None, example="Ученик прошёл дополнительное тестирование")


# ─────────────────────────────────────────────────────────────────────────────
# Ответы учеников (Answers)
# ─────────────────────────────────────────────────────────────────────────────

class AnswerSubmit(BaseModel):
    """Ответ ученика на задачу."""
    task_id: int = Field(..., example=1)
    answer_text: str = Field(..., min_length=1, example="C(52,3) = 22100")


class AnswerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    student_id: int
    task_id: int
    answer_text: str
    is_correct: Optional[bool]
    mastery_delta: Optional[float]
    ai_evaluation: Optional[str]
    ai_confidence: Optional[float]


class AnswerEvaluationResult(BaseModel):
    """Результат оценки ответа ученика."""
    answer_id: int
    is_correct: bool
    mastery_delta: float
    updated_skills: Dict[str, float]
    ai_evaluation: str
    needs_teacher_review: bool
    message: str


# ─────────────────────────────────────────────────────────────────────────────
# Генерация задач (Adaptive Task Generator)
# ─────────────────────────────────────────────────────────────────────────────

class GeneratedTasksResponse(BaseModel):
    """Результат адаптивного подбора задач."""
    student_id: int
    topic_id: int
    topic_name: str
    tasks: List[TaskResponse]
    message: str

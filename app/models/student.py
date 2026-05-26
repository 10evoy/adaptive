from sqlalchemy import Column, Integer, String, JSON, DateTime, Enum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum
from app.core.database import Base


class ABGroup(str, enum.Enum):
    """Группа для A/B-теста."""
    A = "A"  # Адаптивный подбор задач (с ИИ)
    B = "B"  # Стандартный линейный порядок


class Student(Base):
    """
    Профиль ученика.
    anon_hash — анонимизированный идентификатор (хеш от реального ID/имени).
    skills_vector: JSON вида {"комбинаторика": 0.5, "вероятность_событий": 0.8, ...}
    """
    __tablename__ = "students"

    id = Column(Integer, primary_key=True, index=True)
    # Анонимизированный идентификатор (хеш от реального ID/имени)
    anon_hash = Column(String(64), nullable=False, unique=True, index=True)

    # Персональные данные (опциональные)
    first_name = Column(String(100), nullable=True, comment="Имя ученика")
    last_name = Column(String(100), nullable=True, comment="Фамилия ученика")
    grade = Column(Integer, nullable=True, comment="Класс (7, 8 или 9)")
    school = Column(String(255), nullable=True, comment="Название школы")

    # Начальный вектор навыков (задаётся учителем при создании профиля, не меняется)
    initial_skills_vector = Column(JSON, nullable=False, default=dict,
                                   comment="Начальный уровень навыков, заданный учителем")
    # Текущий вектор навыков (обновляется автоматически после каждого ответа)
    skills_vector = Column(JSON, nullable=False, default=dict,
                           comment="Текущий уровень навыков (обновляется BKT)")
    # Группа A/B-теста
    group = Column(Enum(ABGroup), nullable=False, default=ABGroup.A)
    # Текущая активная тема
    current_topic_id = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # Связи
    answers = relationship("Answer", back_populates="student", cascade="all, delete-orphan")
    metrics = relationship("Metric", back_populates="student", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        name = f"{self.first_name} {self.last_name}".strip() or self.anon_hash[:8]
        return f"<Student id={self.id} group={self.group} name={name}>"

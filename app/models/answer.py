from sqlalchemy import Column, Integer, Text, Float, Boolean, ForeignKey, DateTime
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.database import Base


class Answer(Base):
    """
    Ответ ученика на задачу. Хранит результат оценки ИИ и изменение mastery.
    """
    __tablename__ = "answers"

    id = Column(Integer, primary_key=True, index=True)

    # Связи
    student_id = Column(Integer, ForeignKey("students.id"), nullable=False, index=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), nullable=False, index=True)
    student = relationship("Student", back_populates="answers")
    task = relationship("Task", back_populates="answers")

    # Ответ ученика
    answer_text = Column(Text, nullable=False)
    is_correct = Column(Boolean, nullable=True, comment="Правильность ответа (после оценки ИИ)")

    # Переопределение учителем (human-in-the-loop)
    teacher_override = Column(
        Boolean, nullable=True,
        comment="Переопределение учителем: True=верно, False=неверно, None=не переопределено"
    )

    # Изменение уровня владения навыком после этого ответа
    mastery_delta = Column(Float, nullable=True,
                           comment="Изменение mastery: положительное или отрицательное")

    # Оценка ИИ
    ai_evaluation = Column(Text, nullable=True, comment="Текстовая оценка от ИИ")
    ai_confidence = Column(Float, nullable=True, comment="Уверенность ИИ в оценке")

    answered_at = Column(DateTime(timezone=True), server_default=func.now())

    @property
    def effective_is_correct(self) -> bool | None:
        """Итоговая оценка: переопределение учителя имеет приоритет над ИИ."""
        if self.teacher_override is not None:
            return self.teacher_override
        return self.is_correct

    def __repr__(self) -> str:
        return f"<Answer id={self.id} student={self.student_id} task={self.task_id} correct={self.is_correct} override={self.teacher_override}>"

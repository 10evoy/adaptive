from sqlalchemy import Column, Integer, String, Text, Boolean, Float, ForeignKey, ARRAY
from sqlalchemy.orm import relationship
from app.core.database import Base


class Task(Base):
    """
    Учебная задача по теории вероятностей.
    Разметка (тема, сложность, навыки) выполняется ИИ и подтверждается учителем.
    """
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, index=True)
    text = Column(Text, nullable=False, comment="Текст задачи")
    answer = Column(Text, nullable=True, comment="Правильный ответ")
    solution = Column(Text, nullable=True, comment="Подробное решение")

    # Связь с темой
    topic_id = Column(Integer, ForeignKey("topics.id"), nullable=True, index=True)
    topic = relationship("Topic", back_populates="tasks")

    # ИИ-разметка
    difficulty = Column(Integer, nullable=True, comment="Сложность от 1 до 5")
    skills = Column(ARRAY(String), nullable=False, default=list,
                    comment="Навыки, которые проверяет задача")
    tags = Column(ARRAY(String), nullable=False, default=list,
                  comment="Теги для поиска и фильтрации")

    # Статус подтверждения учителем (human-in-the-loop)
    is_approved = Column(Boolean, nullable=False, default=False,
                         comment="True — учитель подтвердил разметку")
    ai_confidence = Column(Float, nullable=True,
                           comment="Уверенность ИИ в разметке (0.0–1.0)")
    ai_raw_response = Column(Text, nullable=True,
                             comment="Сырой ответ ИИ для аудита")

    # Связь с ответами учеников
    answers = relationship("Answer", back_populates="task")

    def __repr__(self) -> str:
        return f"<Task id={self.id} difficulty={self.difficulty} approved={self.is_approved}>"

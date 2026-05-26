from sqlalchemy import Column, Integer, String, Text, ARRAY
from sqlalchemy.orm import relationship
from app.core.database import Base


class Topic(Base):
    """
    Тема учебной программы (e.g., "Комбинаторика", "Вероятность событий").
    Темы связаны между собой через зависимости (prerequisites).
    """
    __tablename__ = "topics"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False, unique=True, index=True)
    description = Column(Text, nullable=True)
    grade = Column(Integer, nullable=False, comment="Класс: 7, 8 или 9")
    # Список ID тем-предпосылок (e.g., [1, 2] — нужно знать темы 1 и 2)
    prerequisite_ids = Column(ARRAY(Integer), nullable=False, default=list)
    # Порядковый номер в учебной последовательности
    order_index = Column(Integer, nullable=False, default=0)

    # Связь с задачами
    tasks = relationship("Task", back_populates="topic", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<Topic id={self.id} name='{self.name}' grade={self.grade}>"

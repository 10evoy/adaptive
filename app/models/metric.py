from sqlalchemy import Column, Integer, String, Float, ForeignKey, DateTime
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.database import Base


class Metric(Base):
    """
    Метрики для A/B-теста и аналитики.
    Хранит произвольные числовые показатели по ученику.
    """
    __tablename__ = "metrics"

    id = Column(Integer, primary_key=True, index=True)

    # Связь с учеником
    student_id = Column(Integer, ForeignKey("students.id"), nullable=False, index=True)
    student = relationship("Student", back_populates="metrics")

    # Название метрики (e.g., "avg_mastery", "tasks_completed", "time_per_task")
    metric_name = Column(String(100), nullable=False, index=True)
    value = Column(Float, nullable=False)

    # Контекст (e.g., тема, период)
    topic_id = Column(Integer, nullable=True)
    period = Column(String(50), nullable=True, comment="e.g., '2026-W08' (неделя)")

    recorded_at = Column(DateTime(timezone=True), server_default=func.now())

    def __repr__(self) -> str:
        return f"<Metric id={self.id} student={self.student_id} {self.metric_name}={self.value}>"

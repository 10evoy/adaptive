from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
try:
    from sqlalchemy.orm import DeclarativeBase
    class Base(DeclarativeBase):
        """Базовый класс для всех SQLAlchemy-моделей."""
        pass
except ImportError:
    from sqlalchemy.orm import declarative_base
    Base = declarative_base()

from app.core.config import settings


engine = create_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,  # Логировать SQL-запросы в режиме DEBUG
    pool_pre_ping=True,   # Проверять соединение перед использованием
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    """
    Dependency для FastAPI — предоставляет сессию БД на время запроса.
    Использование: db: Session = Depends(get_db)
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

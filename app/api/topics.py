"""
API-эндпоинты для управления темами учебной программы.
"""
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.topic import Topic
from app.api.schemas import TopicCreate, TopicUpdate, TopicResponse

router = APIRouter(prefix="/topics", tags=["Темы"])


@router.post("/", response_model=TopicResponse, status_code=status.HTTP_201_CREATED,
             summary="Создать новую тему")
def create_topic(topic_data: TopicCreate, db: Session = Depends(get_db)):
    """
    Создать новую тему учебной программы.
    Учитель задаёт название, класс, зависимости и порядок.
    """
    # Проверить, что тема с таким именем не существует
    existing = db.query(Topic).filter(Topic.name == topic_data.name).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Тема с названием '{topic_data.name}' уже существует (id={existing.id})"
        )

    # Проверить, что все prerequisite_ids существуют
    if topic_data.prerequisite_ids:
        existing_ids = {t.id for t in db.query(Topic.id).all()}
        invalid = set(topic_data.prerequisite_ids) - existing_ids
        if invalid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Темы-предпосылки не найдены: {sorted(invalid)}"
            )

    topic = Topic(**topic_data.model_dump())
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return topic


@router.get("/", response_model=List[TopicResponse], summary="Список всех тем")
def list_topics(grade: int = None, db: Session = Depends(get_db)):
    """
    Получить список всех тем, опционально отфильтрованных по классу (7, 8 или 9).
    Темы отсортированы по порядковому номеру.
    """
    query = db.query(Topic)
    if grade is not None:
        if grade not in (7, 8, 9):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Параметр grade должен быть 7, 8 или 9"
            )
        query = query.filter(Topic.grade == grade)
    return query.order_by(Topic.order_index).all()


@router.get("/{topic_id}", response_model=TopicResponse, summary="Получить тему по ID")
def get_topic(topic_id: int, db: Session = Depends(get_db)):
    """Получить одну тему по её ID."""
    topic = db.query(Topic).filter(Topic.id == topic_id).first()
    if not topic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Тема с id={topic_id} не найдена"
        )
    return topic


@router.patch("/{topic_id}", response_model=TopicResponse, summary="Обновить тему")
def update_topic(topic_id: int, topic_data: TopicUpdate, db: Session = Depends(get_db)):
    """
    Частично обновить тему. Учитель может изменить название, описание,
    зависимости или порядок.
    """
    topic = db.query(Topic).filter(Topic.id == topic_id).first()
    if not topic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Тема с id={topic_id} не найдена"
        )

    update_data = topic_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(topic, field, value)

    db.commit()
    db.refresh(topic)
    return topic


@router.delete("/{topic_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Удалить тему")
def delete_topic(topic_id: int, db: Session = Depends(get_db)):
    """Удалить тему и все связанные задачи."""
    topic = db.query(Topic).filter(Topic.id == topic_id).first()
    if not topic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Тема с id={topic_id} не найдена"
        )
    db.delete(topic)
    db.commit()

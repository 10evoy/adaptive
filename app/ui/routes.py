"""
UI-роутер: Jinja2-шаблоны для Teacher Dashboard.
Все страницы доступны по /ui/...
"""
import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.student import Student, ABGroup
from app.models.task import Task
from app.models.topic import Topic
from app.models.answer import Answer
from app.api.tasks import _pending_annotations
from app.services.ai_chains import annotate_task, evaluate_answer
from app.services.skill_updater import update_student_skills

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ui", tags=["UI"])
templates = Jinja2Templates(directory="app/templates")


# ─────────────────────────────────────────────────────────────────────────────
# Дашборд
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    students = db.query(Student).order_by(Student.id.desc()).limit(10).all()
    # Задачи на проверке: не одобрены и есть pending-разметка в памяти
    pending_task_ids = list(_pending_annotations.keys())
    pending_tasks = db.query(Task).filter(
        Task.id.in_(pending_task_ids),
        Task.is_approved == False
    ).limit(10).all() if pending_task_ids else []

    stats = {
        "students": db.query(Student).count(),
        "tasks_approved": db.query(Task).filter(Task.is_approved == True).count(),
        "tasks_pending": len(pending_task_ids),
        "topics": db.query(Topic).count(),
    }

    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "active": "dashboard",
        "stats": stats,
        "students": students,
        "pending_tasks": pending_tasks,
    })


# ─────────────────────────────────────────────────────────────────────────────
# Ученики
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/students", response_class=HTMLResponse)
def students_list(request: Request, group: Optional[str] = None, db: Session = Depends(get_db)):
    query = db.query(Student)
    if group:
        try:
            query = query.filter(Student.group == ABGroup(group.upper()))
        except ValueError:
            pass
    students = query.order_by(Student.id.desc()).all()
    return templates.TemplateResponse("students.html", {
        "request": request,
        "active": "students",
        "students": students,
        "group_filter": group,
    })


@router.post("/students", response_class=RedirectResponse)
def create_student(
    request: Request,
    anon_hash: str = Form(...),
    first_name: str = Form(""),
    last_name: str = Form(""),
    grade: str = Form(""),
    school: str = Form(""),
    group: str = Form(""),
    initial_skills: str = Form(""),
    db: Session = Depends(get_db),
):
    # Парсинг начальных навыков
    skills = {}
    if initial_skills.strip():
        try:
            skills = json.loads(initial_skills)
        except json.JSONDecodeError:
            pass

    # Группа
    ab_group = ABGroup.A
    if group.upper() in ("A", "B"):
        ab_group = ABGroup(group.upper())
    else:
        import random
        ab_group = random.choice([ABGroup.A, ABGroup.B])

    student = Student(
        anon_hash=anon_hash,
        first_name=first_name or None,
        last_name=last_name or None,
        grade=int(grade) if grade else None,
        school=school or None,
        group=ab_group,
        initial_skills_vector=skills,
        skills_vector=dict(skills),
    )
    db.add(student)
    db.commit()
    return RedirectResponse(f"/ui/students/{student.id}", status_code=303)


@router.get("/students/{student_id}", response_class=HTMLResponse)
def student_detail(request: Request, student_id: int, db: Session = Depends(get_db)):
    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        return RedirectResponse("/ui/students")
    answers = db.query(Answer).filter(
        Answer.student_id == student_id
    ).order_by(Answer.id.desc()).limit(20).all()
    topics = db.query(Topic).order_by(Topic.grade, Topic.order_index).all()
    return templates.TemplateResponse("student_detail.html", {
        "request": request,
        "active": "students",
        "student": student,
        "answers": answers,
        "topics": topics,
    })


@router.post("/students/{student_id}/update", response_class=RedirectResponse)
def update_student(
    student_id: int,
    first_name: str = Form(""),
    last_name: str = Form(""),
    grade: str = Form(""),
    school: str = Form(""),
    current_topic_id: str = Form(""),
    db: Session = Depends(get_db),
):
    student = db.query(Student).filter(Student.id == student_id).first()
    if student:
        student.first_name = first_name or None
        student.last_name = last_name or None
        student.grade = int(grade) if grade else None
        student.school = school or None
        student.current_topic_id = int(current_topic_id) if current_topic_id else None
        db.commit()
    return RedirectResponse(f"/ui/students/{student_id}", status_code=303)


@router.post("/students/{student_id}/skills", response_class=RedirectResponse)
def update_skills(
    student_id: int,
    skills_json: str = Form(...),
    reason: str = Form(""),
    db: Session = Depends(get_db),
):
    student = db.query(Student).filter(Student.id == student_id).first()
    if student:
        try:
            skills = json.loads(skills_json)
            student.skills_vector = skills
            db.commit()
            logger.info("Учитель скорректировал навыки ученика id=%d. Причина: %s", student_id, reason)
        except json.JSONDecodeError:
            pass
    return RedirectResponse(f"/ui/students/{student_id}", status_code=303)


@router.post("/students/{student_id}/answer", response_class=RedirectResponse)
def submit_answer_ui(
    student_id: int,
    task_id: int = Form(...),
    answer_text: str = Form(...),
    db: Session = Depends(get_db),
):
    student = db.query(Student).filter(Student.id == student_id).first()
    task = db.query(Task).filter(Task.id == task_id).first()

    if student and task and task.is_approved:
        try:
            evaluation = evaluate_answer(
                task_text=task.text,
                correct_answer=task.answer or "",
                student_answer=answer_text,
            )
            is_correct = evaluation["is_correct"]

            # BKT обновляет навык по НАЗВАНИЮ ТЕМЫ задачи
            topic = db.query(Topic).filter(Topic.id == task.topic_id).first()
            skill_names = [topic.name] if topic else (task.skills or [])

            updated_skills, deltas = update_student_skills(
                skills_vector=student.skills_vector or {},
                skill_names=skill_names,
                is_correct=is_correct,
                difficulty=task.difficulty,
            )
            avg_delta = sum(deltas.values()) / len(deltas) if deltas else 0.0

            answer = Answer(
                student_id=student_id,
                task_id=task_id,
                answer_text=answer_text,
                is_correct=is_correct,
                mastery_delta=avg_delta,
                ai_evaluation=evaluation.get("evaluation", ""),
                ai_confidence=evaluation.get("confidence"),
            )
            db.add(answer)
            student.skills_vector = updated_skills
            db.commit()
        except Exception as e:
            logger.error("Ошибка оценки ответа: %s", e)

    return RedirectResponse(f"/ui/generate/{student_id}", status_code=303)


@router.post("/students/{student_id}/answers/{answer_id}/override", response_class=RedirectResponse)
def override_answer(
    student_id: int,
    answer_id: int,
    is_correct: str = Form(...),  # "true" или "false"
    db: Session = Depends(get_db),
):
    """Учитель переопределяет оценку ИИ и пересчитывает BKT."""
    answer = db.query(Answer).filter(
        Answer.id == answer_id,
        Answer.student_id == student_id,
    ).first()
    student = db.query(Student).filter(Student.id == student_id).first()

    if answer and student:
        new_correct = is_correct.lower() == "true"
        old_correct = answer.teacher_override if answer.teacher_override is not None else answer.is_correct

        # Обновить поле переопределения
        answer.teacher_override = new_correct

        # Пересчитать BKT: откатить старое обновление и применить новое
        task = db.query(Task).filter(Task.id == answer.task_id).first()
        if task:
            topic = db.query(Topic).filter(Topic.id == task.topic_id).first()
            skill_names = [topic.name] if topic else (task.skills or [])

            skills = dict(student.skills_vector or {})

            # Откатить предыдущий delta (если был)
            if answer.mastery_delta is not None and old_correct is not None:
                for skill in skill_names:
                    if skill in skills:
                        skills[skill] = max(0.0, min(1.0, skills[skill] - answer.mastery_delta))

            # Применить новое BKT-обновление
            updated_skills, deltas = update_student_skills(
                skills_vector=skills,
                skill_names=skill_names,
                is_correct=new_correct,
                difficulty=task.difficulty,
            )
            avg_delta = sum(deltas.values()) / len(deltas) if deltas else 0.0
            answer.mastery_delta = avg_delta
            student.skills_vector = updated_skills

        db.commit()
        logger.info(
            "Учитель переопределил ответ id=%d: %s → %s",
            answer_id, old_correct, new_correct
        )

    return RedirectResponse(f"/ui/students/{student_id}", status_code=303)


# ─────────────────────────────────────────────────────────────────────────────
# Задачи
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/tasks", response_class=HTMLResponse)
def tasks_list(
    request: Request,
    filter: Optional[str] = None,
    topic_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    pending_task_ids = list(_pending_annotations.keys())
    query = db.query(Task)
    if filter == "pending":
        if pending_task_ids:
            query = query.filter(Task.id.in_(pending_task_ids), Task.is_approved == False)
        else:
            # Нет pending-задач — вернуть пустой результат
            query = query.filter(Task.id == -1)
    elif filter == "approved":
        query = query.filter(Task.is_approved == True)
    if topic_id:
        query = query.filter(Task.topic_id == topic_id)

    tasks = query.order_by(Task.id.desc()).all()
    topics = db.query(Topic).order_by(Topic.order_index).all()
    pending_count = len(pending_task_ids)

    return templates.TemplateResponse("tasks.html", {
        "request": request,
        "active": "tasks",
        "tasks": tasks,
        "topics": topics,
        "filter": filter,
        "topic_filter": topic_id,
        "pending_count": pending_count,
    })


@router.post("/tasks", response_class=RedirectResponse)
def create_task(
    text: str = Form(...),
    answer: str = Form(""),
    topic_id: str = Form(""),
    difficulty: str = Form(""),
    db: Session = Depends(get_db),
):
    task = Task(
        text=text,
        answer=answer or None,
        topic_id=int(topic_id) if topic_id else None,
        difficulty=int(difficulty) if difficulty else None,
    )
    db.add(task)
    db.commit()
    return RedirectResponse(f"/ui/tasks/{task.id}", status_code=303)


@router.get("/tasks/{task_id}", response_class=HTMLResponse)
def task_detail(request: Request, task_id: int, db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        return RedirectResponse("/ui/tasks")
    annotation = _pending_annotations.get(task_id)
    return templates.TemplateResponse("task_detail.html", {
        "request": request,
        "active": "tasks",
        "task": task,
        "annotation": annotation,
    })


@router.post("/tasks/{task_id}/annotate", response_class=RedirectResponse)
def annotate_task_ui(task_id: int, db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.id == task_id).first()
    if task:
        try:
            result = annotate_task(task.text)
            task.ai_raw_response = result.get("raw_response")
            task.ai_confidence = result.get("confidence")
            db.commit()
            _pending_annotations[task_id] = result
        except Exception as e:
            logger.error("Ошибка ИИ-разметки задачи id=%d: %s", task_id, e)
    return RedirectResponse(f"/ui/tasks/{task_id}", status_code=303)


@router.post("/tasks/{task_id}/approve", response_class=RedirectResponse)
def approve_task_ui(
    task_id: int,
    topic_id: str = Form(""),
    difficulty: str = Form(""),
    db: Session = Depends(get_db),
):
    task = db.query(Task).filter(Task.id == task_id).first()
    pending = _pending_annotations.get(task_id)
    if task and pending:
        # Найти тему по имени из разметки
        topic_name = pending.get("topic", "")
        topic = db.query(Topic).filter(Topic.name == topic_name).first()
        if topic:
            task.topic_id = topic.id
        if topic_id:
            task.topic_id = int(topic_id)
        task.difficulty = int(difficulty) if difficulty else pending.get("difficulty", 3)
        task.skills = pending.get("skills", [])
        task.is_approved = True
        db.commit()
        _pending_annotations.pop(task_id, None)
    return RedirectResponse(f"/ui/tasks/{task_id}", status_code=303)


@router.post("/tasks/{task_id}/delete", response_class=RedirectResponse)
def delete_task_ui(task_id: int, db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.id == task_id).first()
    if task:
        db.delete(task)
        db.commit()
    return RedirectResponse("/ui/tasks", status_code=303)


# ─────────────────────────────────────────────────────────────────────────────
# Темы
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/topics", response_class=HTMLResponse)
def topics_list(request: Request, db: Session = Depends(get_db)):
    topics = db.query(Topic).order_by(Topic.grade, Topic.order_index).all()
    return templates.TemplateResponse("topics.html", {
        "request": request,
        "active": "topics",
        "topics": topics,
    })


@router.post("/topics", response_class=RedirectResponse)
def create_topic(
    name: str = Form(...),
    description: str = Form(""),
    grade: int = Form(...),
    order_index: int = Form(0),
    prerequisite_ids: str = Form(""),
    db: Session = Depends(get_db),
):
    prereqs = []
    if prerequisite_ids.strip():
        try:
            prereqs = [int(x.strip()) for x in prerequisite_ids.split(",") if x.strip()]
        except ValueError:
            pass

    topic = Topic(
        name=name,
        description=description or None,
        grade=grade,
        order_index=order_index,
        prerequisite_ids=prereqs,
    )
    db.add(topic)
    db.commit()
    return RedirectResponse("/ui/topics", status_code=303)


# ─────────────────────────────────────────────────────────────────────────────
# Генератор задач
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/generate/{student_id}", response_class=HTMLResponse)
def generate_ui(
    request: Request,
    student_id: int,
    count: int = 5,
    db: Session = Depends(get_db),
):
    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        return RedirectResponse("/ui/students")

    result = None
    error = None

    # Вызываем логику генератора напрямую
    try:
        from app.api.generate import _get_next_topic, _select_tasks_for_student, _get_topic_skills

        topic = _get_next_topic(student, db)
        if not topic:
            error = "Нет доступных тем. Добавьте темы через раздел «Темы»."
        else:
            tasks = _select_tasks_for_student(student, topic, db, count=count)
            if not tasks:
                error = f"Нет одобренных задач для темы «{topic.name}». Добавьте и одобрите задачи."
            else:
                skills = student.skills_vector or {}
                topic_skills = _get_topic_skills(topic, db)
                avg_mastery = (
                    sum(skills.get(s, 0.0) for s in topic_skills) / len(topic_skills)
                    if topic_skills else 0.0
                )
                result = {
                    "topic_id": topic.id,
                    "topic_name": topic.name,
                    "tasks": tasks,
                    "message": (
                        f"Подобрано {len(tasks)} задач по теме «{topic.name}» "
                        f"(группа {student.group.value}, mastery={avg_mastery:.0%})"
                    ),
                }
                # Обновить текущую тему
                student.current_topic_id = topic.id
                db.commit()
    except Exception as e:
        error = f"Ошибка генератора: {e}"
        logger.error("Ошибка генератора для student_id=%d: %s", student_id, e)

    return templates.TemplateResponse("generate.html", {
        "request": request,
        "active": "students",
        "student": student,
        "result": result,
        "error": error,
        "count": count,
    })

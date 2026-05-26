# 🎓 Adaptive Learning — Адаптивная система обучения теории вероятностей

Веб-приложение на FastAPI для адаптивного обучения теории вероятностей (7–9 класс).
Учитель управляет учебными траекториями, ИИ (YandexGPT через LangChain) помогает с разметкой задач, оценкой навыков и подбором заданий.

## 🏗️ Архитектура

```
project/
├── app/
│   ├── main.py              # FastAPI приложение
│   ├── api/
│   │   ├── schemas.py       # Pydantic-схемы
│   │   ├── topics.py        # Эндпоинты для тем
│   │   ├── tasks.py         # Эндпоинты для задач + ИИ-разметка
│   │   ├── students.py      # Эндпоинты для учеников + ответы
│   │   └── generate.py      # Адаптивный подбор задач
│   ├── models/              # SQLAlchemy модели
│   │   ├── topic.py         # Темы учебной программы
│   │   ├── task.py          # Задачи
│   │   ├── student.py       # Профили учеников
│   │   ├── answer.py        # Ответы учеников
│   │   └── metric.py        # Метрики для A/B-теста
│   ├── services/
│   │   ├── yandex_gpt.py    # Wrapper для YandexGPT API
│   │   ├── ai_chains.py     # LangChain-цепочки (разметка + оценка)
│   │   └── skill_updater.py # Байесовское обновление навыков (BKT)
│   └── core/
│       ├── config.py        # Настройки из .env
│       └── database.py      # SQLAlchemy engine + session
├── alembic/                 # Миграции БД
├── scripts/
│   ├── seed_data.py         # Тестовые данные (15 тем, 30 задач, 5 учеников)
│   ├── import_tasks.py      # Импорт задач из JSON в БД
│   ├── annotate_tasks.py    # Пакетная ИИ-разметка задач
│   ├── cleanup_tasks.py     # Очистка мусорных задач
│   ├── parse_sdamgia.py     # Парсер oge.sdamgia.ru
│   └── parse_euler.py       # Парсер projecteuler.net
├── data/                    # Датасеты задач (JSON)
└── tests/                   # Тесты
```

## 🚀 Быстрый старт

### 1. Клонировать и настроить окружение

```bash
python3 -m venv venv
source venv/bin/activate  # macOS/Linux
pip install -r requirements.txt
```

### 2. Настроить переменные окружения

```bash
cp .env.example .env
# Отредактировать .env: добавить DATABASE_URL и YANDEX_API_KEY
```

### 3. Создать базу данных PostgreSQL

```bash
createdb adaptive_learning
```

### 4. Применить миграции

```bash
alembic revision --autogenerate -m "initial"
alembic upgrade head
```

### 5. Заполнить тестовыми данными

```bash
python scripts/seed_data.py
```

### 6. Импортировать задачи из датасетов

```bash
# Импорт задач из sdamgia и Project Euler
python scripts/import_tasks.py --source data/sdamgia_tasks.json data/euler_tasks.json
```

### 7. Запустить ИИ-разметку задач (YandexGPT)

```bash
# Разметить все неразмеченные задачи (последовательно, 1 сек между запросами)
python scripts/annotate_tasks.py

# Разметить первые 50 задач и автоматически одобрить уверенные (confidence >= 0.8)
python scripts/annotate_tasks.py --limit 50 --approve-high-confidence

# Разметить только задачи конкретной темы
python scripts/annotate_tasks.py --topic-id 3

# Dry-run: показать что будет размечено, не вызывать API
python scripts/annotate_tasks.py --limit 10 --dry-run

# Перезаписать уже существующую разметку
python scripts/annotate_tasks.py --re-annotate --limit 20
```

> **Примечание**: После разметки задачи с `confidence < 0.8` требуют подтверждения учителем
> через `POST /api/v1/tasks/{id}/approve`. Флаг `--approve-high-confidence` автоматически
> одобряет задачи с высокой уверенностью ИИ.

### 8. Запустить сервер

```bash
uvicorn app.main:app --reload
```

Открыть документацию: http://localhost:8000/docs

## 📡 API Эндпоинты

### Темы (`/api/v1/topics`)

| Метод | URL | Описание |
|-------|-----|----------|
| `GET` | `/api/v1/topics` | Список всех тем |
| `GET` | `/api/v1/topics?grade=7` | Темы для 7 класса |
| `POST` | `/api/v1/topics` | Создать тему |
| `GET` | `/api/v1/topics/{id}` | Получить тему |
| `PATCH` | `/api/v1/topics/{id}` | Обновить тему |
| `DELETE` | `/api/v1/topics/{id}` | Удалить тему |

### Задачи (`/api/v1/tasks`)

| Метод | URL | Описание |
|-------|-----|----------|
| `GET` | `/api/v1/tasks` | Список задач |
| `POST` | `/api/v1/tasks` | Добавить задачу |
| `GET` | `/api/v1/tasks/{id}` | Получить задачу |
| `PATCH` | `/api/v1/tasks/{id}` | Обновить задачу |
| `DELETE` | `/api/v1/tasks/{id}` | Удалить задачу |
| `POST` | `/api/v1/tasks/{id}/annotate` | 🤖 ИИ-разметка задачи |
| `POST` | `/api/v1/tasks/{id}/approve` | ✅ Учитель подтверждает разметку |
| `GET` | `/api/v1/tasks/pending/review` | Задачи, ожидающие проверки |

## 🤖 Workflow ИИ-разметки (Human-in-the-loop)

```
1. Учитель добавляет задачу: POST /api/v1/tasks
2. Запускает ИИ-разметку:   POST /api/v1/tasks/{id}/annotate
   → YandexGPT определяет тему, сложность, навыки
   → Если confidence < 0.8 → needs_review=True (уведомление учителю)
3. Учитель проверяет и подтверждает: POST /api/v1/tasks/{id}/approve
   → Можно скорректировать тему/сложность/навыки
   → Задача помечается is_approved=True
```

## ⚙️ Настройки (.env)

```env
DATABASE_URL=postgresql://user:password@localhost:5432/adaptive_learning
YANDEX_API_KEY=your_api_key
YANDEX_FOLDER_ID=your_folder_id
YANDEX_GPT_MODEL=yandexgpt-lite
AI_CONFIDENCE_THRESHOLD=0.8
DEBUG=True
```

## 🗺️ Дорожная карта

- [x] **Фаза 1**: База знаний (темы, задачи, ИИ-разметка, human-in-the-loop)
- [x] **Фаза 2**: Профили учеников (навыки, Байесовское обновление BKT, A/B-группы)
- [x] **Фаза 3**: Адаптивный генератор задач (граф зависимостей тем, mastery-based выбор)
- [ ] **Фаза 4**: Teacher Dashboard
- [ ] **Фаза 5**: A/B-тест и аналитика

## 🛠️ Технологии

- **Backend**: Python 3.10+, FastAPI, SQLAlchemy 2.0
- **Database**: PostgreSQL + Alembic (миграции)
- **AI**: LangChain + YandexGPT API
- **Testing**: pytest, httpx, faker

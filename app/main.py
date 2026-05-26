"""
Главный файл FastAPI-приложения.
Адаптивная система обучения теории вероятностей (7–9 класс).
"""
import logging
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api import topics, tasks, students, generate
from app.ui import routes as ui_routes
from app.core.config import settings

# Настройка логирования
logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Создание приложения
# ─────────────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Adaptive Learning API",
    description=(
        "API для адаптивной системы обучения теории вероятностей (7–9 класс). "
        "Учитель управляет темами и задачами, ИИ помогает с разметкой и подбором заданий."
    ),
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# ─────────────────────────────────────────────────────────────────────────────
# Middleware
# ─────────────────────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # В продакшне — конкретные домены
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Логировать все входящие запросы."""
    logger.info("→ %s %s", request.method, request.url.path)
    response = await call_next(request)
    logger.info("← %s %s [%d]", request.method, request.url.path, response.status_code)
    return response


# ─────────────────────────────────────────────────────────────────────────────
# Роутеры
# ─────────────────────────────────────────────────────────────────────────────

app.include_router(topics.router, prefix="/api/v1")
app.include_router(tasks.router, prefix="/api/v1")
app.include_router(students.router, prefix="/api/v1")
app.include_router(generate.router, prefix="/api/v1")
app.include_router(ui_routes.router)


# ─────────────────────────────────────────────────────────────────────────────
# Базовые эндпоинты
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/", tags=["Root"])
def root():
    """Редирект на UI-дашборд."""
    return RedirectResponse(url="/ui/")


@app.get("/health", tags=["Root"])
def health_check():
    """Health check для мониторинга."""
    return {"status": "healthy"}

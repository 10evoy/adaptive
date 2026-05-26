"""
LangChain-цепочки для работы с ИИ.
Модуль 1: Разметка задач (Knowledge Base).
Модуль 2: Оценка ответов учеников.
Совместимо с LangChain 1.x.
"""
import logging
from typing import Optional

from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import StrOutputParser

from app.services.yandex_gpt import YandexGPT, parse_json_from_llm_response
from app.core.config import settings

logger = logging.getLogger(__name__)

# Инициализация LLM (один экземпляр на всё приложение)
_llm: Optional[YandexGPT] = None


def get_llm() -> YandexGPT:
    """Получить или создать экземпляр YandexGPT."""
    global _llm
    if _llm is None:
        _llm = YandexGPT()
    return _llm


# ─────────────────────────────────────────────────────────────────────────────
# Цепочка 1: Разметка задачи (тема, сложность, навыки)
# ─────────────────────────────────────────────────────────────────────────────

ANNOTATION_PROMPT_TEMPLATE = """Ты — эксперт по математике для 7–9 классов, специализирующийся на теории вероятностей и комбинаторике.

Проанализируй следующую учебную задачу и верни результат СТРОГО в формате JSON.

Задача:
{task_text}

Доступные темы (выбери ОДНУ наиболее подходящую):

7 класс:
- tables_diagrams (Таблицы и диаграммы: чтение таблиц, столбчатые и круговые диаграммы)
- descriptive_statistics (Описательная статистика: среднее арифметическое, размах, мода, медиана)
- random_events (Случайные события: достоверные/невозможные события, экспериментальная частота)
- enumeration (Перебор вариантов: дерево возможных исходов, подсчёт исходов без формул)

8 класс:
- weighted_mean (Взвешенное среднее и меры центра: взвешенное среднее, выбор меры центра)
- sets_combinatorics (Множества и комбинаторика: объединение/пересечение множеств, правило умножения, перестановки)
- classical_probability (Классическая вероятность: классическое определение, пространство элементарных исходов)
- event_operations (Операции над событиями: сумма/произведение событий, противоположное событие, несовместные события)
- independent_events (Независимые события: умножение вероятностей, статистическая устойчивость частот)

9 класс:
- combinatorics (Комбинаторика: факториал, перестановки Pₙ, размещения Aₙᵏ, сочетания Cₙᵏ, бином Ньютона)
- probability_axioms (Аксиоматика и сложение вероятностей: формула включений-исключений, формула Бернулли)
- conditional_probability (Условная вероятность: P(A|B), формула умножения для зависимых событий, формула Байеса)
- random_variables (Случайные величины: таблица распределения, математическое ожидание M(X))
- rv_characteristics (Числовые характеристики СВ: дисперсия D(X), стандартное отклонение σ(X))
- statistics_analysis (Статистика и анализ данных: выборка, репрезентативность, критический анализ графиков)

Верни JSON следующей структуры:
{{
  "topic": "<одна из тем выше>",
  "difficulty": <целое число от 1 до 5>,
  "skills": ["<навык 1>", "<навык 2>", ...],
  "confidence": <число от 0.0 до 1.0>,
  "reasoning": "<краткое объяснение классификации>"
}}

Где:
- difficulty 1 = очень простая (прямое применение формулы)
- difficulty 3 = средняя (нужно выбрать подход)
- difficulty 5 = очень сложная (нестандартное решение, несколько шагов)
- skills — конкретные математические навыки (e.g., "применение формулы сочетаний", "построение дерева событий")
- confidence — насколько ты уверен в классификации (1.0 = полная уверенность)

Ответ (только JSON, без пояснений):"""

ANNOTATION_PROMPT = PromptTemplate(
    input_variables=["task_text"],
    template=ANNOTATION_PROMPT_TEMPLATE,
)


def annotate_task(task_text: str) -> dict:
    """
    Запустить ИИ-разметку задачи через YandexGPT.

    Возвращает словарь:
    {
        "topic": str,
        "difficulty": int,
        "skills": list[str],
        "confidence": float,
        "reasoning": str,
        "raw_response": str  # для аудита
    }

    Raises:
        RuntimeError: если API недоступен
        ValueError: если ответ не удалось распарсить
    """
    llm = get_llm()

    # LangChain 1.x: используем LCEL (pipe) вместо устаревшего LLMChain
    chain = ANNOTATION_PROMPT | llm | StrOutputParser()

    logger.info("Запуск ИИ-разметки задачи (длина текста: %d символов)", len(task_text))
    raw_response = chain.invoke({"task_text": task_text})
    logger.debug("Сырой ответ ИИ: %s", raw_response[:500])

    parsed = parse_json_from_llm_response(raw_response)

    # Валидация обязательных полей
    required_fields = ["topic", "difficulty", "skills", "confidence"]
    for field in required_fields:
        if field not in parsed:
            raise ValueError(f"ИИ не вернул обязательное поле: {field}")

    # Нормализация (защита от None — модель может вернуть null для коротких задач)
    raw_difficulty = parsed.get("difficulty")
    parsed["difficulty"] = max(1, min(5, int(raw_difficulty))) if raw_difficulty is not None else 3
    raw_confidence = parsed.get("confidence")
    parsed["confidence"] = max(0.0, min(1.0, float(raw_confidence))) if raw_confidence is not None else 0.5
    parsed["skills"] = [str(s) for s in parsed.get("skills") or []]
    parsed["raw_response"] = raw_response

    # Флаг: нужно ли подтверждение учителя
    parsed["needs_review"] = parsed["confidence"] < settings.AI_CONFIDENCE_THRESHOLD

    logger.info(
        "Разметка завершена: topic=%s, difficulty=%d, confidence=%.2f, needs_review=%s",
        parsed["topic"], parsed["difficulty"], parsed["confidence"], parsed["needs_review"]
    )

    return parsed


# ─────────────────────────────────────────────────────────────────────────────
# Цепочка 2: Оценка ответа ученика
# ─────────────────────────────────────────────────────────────────────────────

EVALUATION_PROMPT_TEMPLATE = """Ты — учитель математики, проверяющий ответы учеников по теории вероятностей (7–9 класс).

Задача:
{task_text}

Правильный ответ:
{correct_answer}

Ответ ученика:
{student_answer}

Оцени ответ ученика и верни результат СТРОГО в формате JSON:
{{
  "is_correct": <true или false>,
  "confidence": <число от 0.0 до 1.0>,
  "evaluation": "<краткая оценка: что правильно, что нет>",
  "hint": "<подсказка для ученика если ответ неправильный, иначе пустая строка>"
}}

Критерии оценки:
- is_correct=true если ответ математически верен (допускаются разные формы записи)
- is_correct=false если есть принципиальная ошибка
- confidence — насколько ты уверен в оценке (низкая если ответ неоднозначен)
- evaluation — 1-2 предложения для учителя
- hint — подсказка для ученика (не давай полное решение!)

Ответ (только JSON):"""

EVALUATION_PROMPT = PromptTemplate(
    input_variables=["task_text", "correct_answer", "student_answer"],
    template=EVALUATION_PROMPT_TEMPLATE,
)


def evaluate_answer(task_text: str, correct_answer: str, student_answer: str) -> dict:
    """
    Оценить ответ ученика через YandexGPT.

    Возвращает словарь:
    {
        "is_correct": bool,
        "confidence": float,
        "evaluation": str,
        "hint": str,
        "needs_review": bool,
        "raw_response": str
    }
    """
    llm = get_llm()
    chain = EVALUATION_PROMPT | llm | StrOutputParser()

    logger.info("Оценка ответа ученика (длина ответа: %d символов)", len(student_answer))
    raw_response = chain.invoke({
        "task_text": task_text,
        "correct_answer": correct_answer or "не указан",
        "student_answer": student_answer,
    })

    parsed = parse_json_from_llm_response(raw_response)

    # Валидация
    if "is_correct" not in parsed:
        raise ValueError("ИИ не вернул поле is_correct")

    parsed["is_correct"] = bool(parsed["is_correct"])
    parsed["confidence"] = max(0.0, min(1.0, float(parsed.get("confidence", 0.5))))
    parsed["evaluation"] = str(parsed.get("evaluation", ""))
    parsed["hint"] = str(parsed.get("hint", ""))
    parsed["needs_review"] = parsed["confidence"] < settings.AI_CONFIDENCE_THRESHOLD
    parsed["raw_response"] = raw_response

    logger.info(
        "Оценка завершена: is_correct=%s, confidence=%.2f, needs_review=%s",
        parsed["is_correct"], parsed["confidence"], parsed["needs_review"]
    )

    return parsed

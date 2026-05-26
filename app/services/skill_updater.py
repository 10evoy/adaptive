"""
Модуль обновления навыков ученика.
Использует Байесовское обновление (упрощённая модель BKT — Bayesian Knowledge Tracing).

Логика:
- Каждый навык имеет значение mastery от 0.0 до 1.0
- При правильном ответе mastery растёт (с учётом вероятности угадывания)
- При неправильном ответе mastery падает (с учётом вероятности случайной ошибки)
- Параметры модели настраиваемые
"""
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Параметры BKT-модели (можно вынести в config)
# ─────────────────────────────────────────────────────────────────────────────

# Вероятность перехода: ученик "выучил" навык после одного правильного ответа
P_LEARN = 0.3

# Вероятность угадывания: ученик не знает, но ответил правильно
P_GUESS = 0.2

# Вероятность ошибки: ученик знает, но ответил неправильно (невнимательность)
P_SLIP = 0.1

# Минимальное и максимальное значение mastery
MASTERY_MIN = 0.0
MASTERY_MAX = 1.0

# Порог "освоения" навыка (для определения готовности к следующей теме)
MASTERY_THRESHOLD = 0.8


def bayesian_update(
    prior_mastery: float,
    is_correct: bool,
    p_learn: float = P_LEARN,
    p_guess: float = P_GUESS,
    p_slip: float = P_SLIP,
) -> tuple[float, float]:
    """
    Байесовское обновление уровня владения навыком (BKT).

    Args:
        prior_mastery: текущий уровень mastery (0.0–1.0)
        is_correct: правильный ли ответ
        p_learn: вероятность обучения за один шаг
        p_guess: вероятность угадывания
        p_slip: вероятность случайной ошибки

    Returns:
        (new_mastery, mastery_delta) — новый уровень и изменение
    """
    prior = max(MASTERY_MIN, min(MASTERY_MAX, prior_mastery))

    if is_correct:
        # P(correct | mastery) = mastery*(1-slip) + (1-mastery)*guess
        p_correct = prior * (1 - p_slip) + (1 - prior) * p_guess
        # Байесовское обновление: P(mastery | correct)
        posterior = (prior * (1 - p_slip)) / p_correct if p_correct > 0 else prior
    else:
        # P(wrong | mastery) = mastery*slip + (1-mastery)*(1-guess)
        p_wrong = prior * p_slip + (1 - prior) * (1 - p_guess)
        # Байесовское обновление: P(mastery | wrong)
        posterior = (prior * p_slip) / p_wrong if p_wrong > 0 else prior

    # Учесть вероятность обучения (переход к знанию)
    posterior_with_learn = posterior + (1 - posterior) * p_learn

    # Ограничить диапазон
    new_mastery = max(MASTERY_MIN, min(MASTERY_MAX, posterior_with_learn))
    mastery_delta = new_mastery - prior

    logger.debug(
        "BKT update: prior=%.3f, correct=%s → posterior=%.3f (delta=%.3f)",
        prior, is_correct, new_mastery, mastery_delta
    )

    return new_mastery, mastery_delta


def update_student_skills(
    skills_vector: dict,
    skill_names: list[str],
    is_correct: bool,
    difficulty: Optional[int] = None,
) -> tuple[dict, dict]:
    """
    Обновить вектор навыков ученика после ответа на задачу.

    Args:
        skills_vector: текущий вектор навыков {skill_name: mastery}
        skill_names: список навыков, которые проверяет задача
        is_correct: правильный ли ответ
        difficulty: сложность задачи (1–5), влияет на скорость обучения

    Returns:
        (updated_skills_vector, deltas) — обновлённый вектор и словарь изменений
    """
    updated = dict(skills_vector)
    deltas = {}

    # Адаптировать p_learn в зависимости от сложности задачи
    # Сложные задачи дают больший прирост при правильном ответе
    p_learn_adjusted = P_LEARN
    if difficulty is not None:
        # difficulty 1 → p_learn=0.15, difficulty 5 → p_learn=0.45
        p_learn_adjusted = P_LEARN * (0.5 + difficulty * 0.1)
        p_learn_adjusted = max(0.1, min(0.5, p_learn_adjusted))

    for skill in skill_names:
        prior = updated.get(skill, 0.0)
        new_mastery, delta = bayesian_update(
            prior_mastery=prior,
            is_correct=is_correct,
            p_learn=p_learn_adjusted,
        )
        updated[skill] = round(new_mastery, 4)
        deltas[skill] = round(delta, 4)

    logger.info(
        "Навыки обновлены: %d навыков, correct=%s, deltas=%s",
        len(skill_names), is_correct, deltas
    )

    return updated, deltas


def get_weakest_skills(skills_vector: dict, top_n: int = 3) -> list[str]:
    """Вернуть список наиболее слабых навыков (для приоритизации задач)."""
    sorted_skills = sorted(skills_vector.items(), key=lambda x: x[1])
    return [skill for skill, _ in sorted_skills[:top_n]]


def is_topic_mastered(skills_vector: dict, topic_skills: list[str]) -> bool:
    """
    Проверить, освоена ли тема (все навыки темы выше порога MASTERY_THRESHOLD).
    """
    if not topic_skills:
        return False
    masteries = [skills_vector.get(skill, 0.0) for skill in topic_skills]
    avg_mastery = sum(masteries) / len(masteries)
    return avg_mastery >= MASTERY_THRESHOLD

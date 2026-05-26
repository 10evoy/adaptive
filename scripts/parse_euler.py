"""
Парсер задач по вероятности и комбинаторике с сайта projecteuler.net.

Парсит задачи, связанные с темами:
- probability, chance, random, dice, coin
- combinatorics, permutations, arrangements
- poker, cards, lottery, expected value

Запуск:
    python scripts/parse_euler.py

Результат сохраняется в data/euler_tasks.json
"""
import json
import time
import os
import re
import logging

import requests
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

BASE_URL = "https://projecteuler.net"
REQUEST_DELAY = 2.0  # Вежливая задержка (сайт не любит быстрые запросы)

# Ключевые слова для фильтрации задач по теме
PROBABILITY_KEYWORDS = [
    "probability", "chance", "random", "dice", "coin",
    "combinat", "permut", "arrange", "select", "choose",
    "poker", "card", "lottery", "expectation", "expected",
    "distribution", "stochastic",
]

# Маппинг тем Project Euler → topic_hint нашего проекта (15 тем, ФГОС 7–9 кл.)
TOPIC_MAPPING = {
    # Комбинаторика (9 кл.)
    "permut":    "combinatorics",
    "combinat":  "combinatorics",
    "arrange":   "combinatorics",
    "select":    "combinatorics",
    "choose":    "combinatorics",
    # Случайные величины / математическое ожидание (9 кл.)
    "expectation":  "random_variables",
    "expected":     "random_variables",
    "distribution": "random_variables",
    # Условная вероятность / деревья (9 кл.)
    "conditional":  "conditional_probability",
    "dependent":    "conditional_probability",
    # Аксиоматика и сложение вероятностей (9 кл.)
    "probability":  "probability_axioms",
    "random":       "probability_axioms",
    "poker":        "probability_axioms",
    "card":         "probability_axioms",
    # Независимые события (8 кл.)
    "dice":    "independent_events",
    "coin":    "independent_events",
    # Классическая вероятность (8 кл.)
    "chance":  "classical_probability",
    "lottery": "classical_probability",
}


def get_all_problem_ids() -> list[tuple[int, str]]:
    """Получить список всех задач с их названиями."""
    all_problems = []

    for page in range(1, 25):
        url = f"{BASE_URL}/archives;page={page}"
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            r.raise_for_status()
        except requests.RequestException as e:
            logger.error("Ошибка запроса страницы %d: %s", page, e)
            break

        soup = BeautifulSoup(r.text, "lxml")
        table = soup.find("table", id="problems_table")
        if not table:
            break

        rows = table.find_all("tr")[1:]
        if not rows:
            break

        for row in rows:
            cols = row.find_all("td")
            if cols:
                try:
                    num = int(cols[0].get_text(strip=True))
                    title = cols[1].get_text(strip=True) if len(cols) > 1 else ""
                    all_problems.append((num, title))
                except ValueError:
                    continue

        logger.info("Страница %d: %d задач (всего: %d)", page, len(rows), len(all_problems))
        time.sleep(0.5)

    return all_problems


def filter_probability_problems(all_problems: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Отфильтровать задачи по ключевым словам."""
    return [
        (num, title) for num, title in all_problems
        if any(kw in title.lower() for kw in PROBABILITY_KEYWORDS)
    ]


def detect_topic(title: str, text: str) -> str:
    """Определить тему задачи по ключевым словам."""
    combined = (title + " " + text).lower()
    for kw, topic in TOPIC_MAPPING.items():
        if kw in combined:
            return topic
    return "probability_axioms"


def estimate_difficulty(text: str, problem_num: int) -> int:
    """
    Оценить сложность задачи.
    Project Euler задачи в целом сложные (4-5), но ранние проще.
    """
    if problem_num <= 50:
        return 3
    elif problem_num <= 150:
        return 4
    else:
        return 5


def parse_problem_page(problem_num: int, title: str) -> dict | None:
    """Парсить страницу одной задачи Project Euler."""
    url = f"{BASE_URL}/problem={problem_num}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
    except requests.RequestException as e:
        logger.error("Ошибка запроса задачи #%d: %s", problem_num, e)
        return None

    soup = BeautifulSoup(r.text, "lxml")

    # Текст задачи
    content_div = soup.find("div", class_="problem_content")
    if not content_div:
        logger.warning("Задача #%d: не найден div.problem_content", problem_num)
        return None

    # Получить текст с сохранением структуры
    text = content_div.get_text(separator=" ")
    text = re.sub(r"\s+", " ", text).strip()

    if not text or len(text) < 20:
        return None

    # Определить тему
    topic = detect_topic(title, text)
    difficulty = estimate_difficulty(text, problem_num)

    # Теги
    tags = ["Project Euler", f"PE#{problem_num}"]
    for kw in PROBABILITY_KEYWORDS:
        if kw in (title + " " + text).lower():
            tags.append(kw)

    return {
        "source_id": problem_num,
        "source": "projecteuler.net",
        "title": title,
        "text": f"[Project Euler #{problem_num}] {title}\n\n{text}",
        "answer": "",  # Ответы на PE не публикуются открыто
        "solution": "",
        "topic_hint": topic,
        "difficulty": difficulty,
        "grade": 9,  # Все задачи PE — продвинутый уровень
        "tags": list(set(tags)),
        "source_url": url,
    }


def parse_euler_problems(max_problems: int = 60) -> list[dict]:
    """Парсить задачи Project Euler по вероятности/комбинаторике."""
    logger.info("Получение списка всех задач Project Euler...")
    all_problems = get_all_problem_ids()
    logger.info("Всего задач: %d", len(all_problems))

    # Фильтрация по теме
    prob_problems = filter_probability_problems(all_problems)
    logger.info("Задач по вероятности/комбинаторике: %d", len(prob_problems))

    # Ограничить количество
    prob_problems = prob_problems[:max_problems]

    tasks = []
    for i, (num, title) in enumerate(prob_problems):
        logger.info("[%d/%d] Парсинг задачи #%d: %s", i + 1, len(prob_problems), num, title)
        task = parse_problem_page(num, title)
        if task:
            tasks.append(task)
            logger.info("  ✓ Добавлена (тема: %s, сложность: %d)", task["topic_hint"], task["difficulty"])
        else:
            logger.warning("  ✗ Пропущена")
        time.sleep(REQUEST_DELAY)

    return tasks


def save_results(tasks: list[dict], output_path: str = "data/euler_tasks.json"):
    """Сохранить результаты в JSON."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False, indent=2)
    logger.info("Сохранено %d задач в %s", len(tasks), output_path)


def main():
    logger.info("Запуск парсера projecteuler.net")
    tasks = parse_euler_problems(max_problems=58)

    logger.info("\n=== ИТОГ ===")
    logger.info("Всего задач: %d", len(tasks))

    from collections import Counter
    topic_counts = Counter(t["topic_hint"] for t in tasks)
    for topic, count in topic_counts.items():
        logger.info("  %s: %d задач", topic, count)

    save_results(tasks)

    print("\n=== ПРИМЕРЫ ЗАДАЧ ===")
    for task in tasks[:3]:
        print(f"\n#{task['source_id']}: {task['title']}")
        print(f"Тема: {task['topic_hint']}, Сложность: {task['difficulty']}")
        print(f"Текст: {task['text'][:200]}...")


if __name__ == "__main__":
    main()

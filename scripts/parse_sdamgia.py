"""
Парсер задач по теории вероятностей с сайта oge.sdamgia.ru.

Стратегия:
1. Получить список ID задач через ?all=1 (все задачи темы)
2. Парсить каждую задачу по ID через /problem?id=XXX

Темы:
- Тема 20: Вероятность (ОГЭ, основная)
- Тема 10: Вероятность (ОГЭ, базовая)
- Тема 6:  Комбинаторика (ОГЭ)

Запуск:
    python scripts/parse_sdamgia.py

Результат: data/sdamgia_tasks.json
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

BASE_URL = "https://oge.sdamgia.ru"
REQUEST_DELAY = 0.8

# Темы: (id, название, grade)
THEMES = [
    (20, "Вероятность событий", 9),
    (10, "Вероятность (базовая)", 7),
    (6,  "Комбинаторика", 8),
]


def clean_text(text: str) -> str:
    text = text.replace("\u00ad", "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def get_problem_ids_for_theme(theme_id: int) -> list[int]:
    """Получить все ID задач по теме через ?all=1."""
    url = f"{BASE_URL}/test?theme={theme_id}&all=1"
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
    except requests.RequestException as e:
        logger.error("Ошибка запроса темы %d: %s", theme_id, e)
        return []

    soup = BeautifulSoup(r.text, "lxml")

    # Собрать все уникальные ID задач из ссылок
    ids = set()
    for link in soup.find_all("a", href=lambda h: h and "/problem?id=" in str(h)):
        match = re.search(r"id=(\d+)", link["href"])
        if match:
            ids.add(int(match.group(1)))

    # Также собрать из div.prob_maindiv
    for div in soup.find_all("div", class_="prob_maindiv"):
        prob_nums = div.find("span", class_="prob_nums")
        if prob_nums:
            link = prob_nums.find("a")
            if link and link.get("href"):
                match = re.search(r"id=(\d+)", link["href"])
                if match:
                    ids.add(int(match.group(1)))

    return sorted(ids)


def parse_problem_by_id(problem_id: int) -> dict | None:
    """Парсить одну задачу по её ID."""
    url = f"{BASE_URL}/problem?id={problem_id}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
    except requests.RequestException as e:
        logger.error("Ошибка запроса задачи #%d: %s", problem_id, e)
        return None

    soup = BeautifulSoup(r.text, "lxml")

    # Найти основной div задачи
    prob_div = soup.find("div", class_="prob_maindiv")
    if not prob_div:
        # Попробовать альтернативную структуру
        prob_div = soup.find("div", id=f"maindiv{problem_id}")
    if not prob_div:
        logger.warning("Задача #%d: не найден div задачи", problem_id)
        return None

    # Текст задачи
    pbody = prob_div.find("div", class_="pbody")
    if not pbody:
        return None
    text = clean_text(pbody.get_text(separator=" "))
    if not text or len(text) < 10:
        return None

    # Решение
    solution_div = prob_div.find("div", class_="solution")
    solution = ""
    if solution_div:
        solution = clean_text(solution_div.get_text(separator=" "))
        solution = re.sub(r"^Ре[шщ]ение\.?\s*", "", solution)

    # Ответ
    answer_div = prob_div.find("div", class_="answer")
    answer = ""
    if answer_div:
        answer = clean_text(answer_div.get_text())
        answer = re.sub(r"^Ответ:?\s*", "", answer).strip()

    return {
        "source_id": problem_id,
        "source": "oge.sdamgia.ru",
        "source_url": url,
        "text": text,
        "answer": answer,
        "solution": solution,
    }


def parse_all_themes() -> list[dict]:
    """Парсить все темы."""
    all_tasks = []
    seen_ids = set()

    for theme_id, theme_name, grade in THEMES:
        logger.info("Тема %d: '%s' (класс %d)", theme_id, theme_name, grade)

        # Шаг 1: получить список ID
        problem_ids = get_problem_ids_for_theme(theme_id)
        logger.info("  Найдено %d задач по теме", len(problem_ids))

        if not problem_ids:
            logger.warning("  Нет задач для темы %d", theme_id)
            continue

        # Шаг 2: парсить каждую задачу
        theme_tasks = []
        for i, pid in enumerate(problem_ids):
            if pid in seen_ids:
                continue

            task = parse_problem_by_id(pid)
            if task:
                task["grade"] = grade
                task["theme_name"] = theme_name
                task["tags"] = ["ОГЭ", theme_name]
                theme_tasks.append(task)
                seen_ids.add(pid)

            if (i + 1) % 10 == 0:
                logger.info("  Прогресс: %d/%d", i + 1, len(problem_ids))

            time.sleep(REQUEST_DELAY)

        logger.info("  Итого по теме '%s': %d задач", theme_name, len(theme_tasks))
        all_tasks.extend(theme_tasks)
        time.sleep(REQUEST_DELAY)

    return all_tasks


def save_results(tasks: list[dict], output_path: str = "data/sdamgia_tasks.json"):
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False, indent=2)
    logger.info("Сохранено %d задач в %s", len(tasks), output_path)


def main():
    logger.info("Запуск парсера oge.sdamgia.ru")
    tasks = parse_all_themes()

    logger.info("\n=== ИТОГ ===")
    logger.info("Всего задач: %d", len(tasks))

    from collections import Counter
    theme_counts = Counter(t["theme_name"] for t in tasks)
    for theme, count in theme_counts.items():
        logger.info("  %s: %d задач", theme, count)

    save_results(tasks)

    print("\n=== ПРИМЕРЫ ===")
    for task in tasks[:3]:
        print(f"\nID: {task['source_id']} | Тема: {task['theme_name']}")
        print(f"Текст: {task['text'][:150]}")
        print(f"Ответ: {task['answer']}")


if __name__ == "__main__":
    main()

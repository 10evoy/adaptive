"""
Кастомный wrapper для YandexGPT API.
Совместим с LangChain 1.x (использует BaseLLM из langchain-core).
"""
import json
import logging
import re
from typing import Any, List, Optional

import requests
from langchain_core.language_models.llms import BaseLLM
from langchain_core.outputs import Generation, LLMResult
from pydantic import Field

from app.core.config import settings

logger = logging.getLogger(__name__)


class YandexGPT(BaseLLM):
    """
    LangChain-совместимый wrapper для YandexGPT API.
    Документация: https://cloud.yandex.ru/docs/yandexgpt/
    """
    api_key: str = Field(default="")
    folder_id: str = Field(default="")
    model_uri: str = Field(default="")
    temperature: float = Field(default=0.3)
    max_tokens: int = Field(default=1000)

    def __init__(self, **kwargs: Any):
        # Подставить значения из settings если не переданы явно
        if "api_key" not in kwargs:
            kwargs["api_key"] = settings.YANDEX_API_KEY
        if "folder_id" not in kwargs:
            kwargs["folder_id"] = settings.YANDEX_FOLDER_ID
        super().__init__(**kwargs)
        if not self.model_uri:
            object.__setattr__(
                self,
                "model_uri",
                f"gpt://{self.folder_id}/{settings.YANDEX_GPT_MODEL}/latest"
            )

    @property
    def _llm_type(self) -> str:
        return "yandexgpt"

    def _generate(
        self,
        prompts: List[str],
        stop: Optional[List[str]] = None,
        **kwargs: Any,
    ) -> LLMResult:
        """Отправить запросы к YandexGPT API."""
        generations = []
        for prompt in prompts:
            text = self._call_api(prompt)
            generations.append([Generation(text=text)])
        return LLMResult(generations=generations)

    def _call_api(self, prompt: str) -> str:
        """Отправить один запрос к YandexGPT API и вернуть текст ответа."""
        url = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
        headers = {
            "Authorization": f"Api-Key {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "modelUri": self.model_uri,
            "completionOptions": {
                "stream": False,
                "temperature": self.temperature,
                "maxTokens": str(self.max_tokens),
            },
            "messages": [
                {"role": "user", "text": prompt}
            ],
        }

        try:
            response = requests.post(url, headers=headers, json=payload, timeout=30)
            response.raise_for_status()
            data = response.json()
            text = data["result"]["alternatives"][0]["message"]["text"]
            logger.info("YandexGPT response received, length=%d", len(text))
            return text
        except requests.exceptions.RequestException as e:
            logger.error("YandexGPT API error: %s", e)
            raise RuntimeError(f"YandexGPT API недоступен: {e}") from e
        except (KeyError, IndexError) as e:
            logger.error("Unexpected YandexGPT response format: %s", e)
            raise RuntimeError(f"Неожиданный формат ответа YandexGPT: {e}") from e

    @property
    def _identifying_params(self) -> dict:
        return {
            "model_uri": self.model_uri,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }


def parse_json_from_llm_response(text: str) -> dict:
    """
    Извлечь JSON из ответа LLM.
    Модель может обернуть JSON в markdown-блок ```json ... ```.
    """
    # Убрать markdown-обёртку если есть
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0].strip()
    elif "```" in text:
        text = text.split("```")[1].split("```")[0].strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Попытка найти JSON-объект в тексте
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            return json.loads(match.group())
        raise ValueError(f"Не удалось извлечь JSON из ответа: {text[:200]}")

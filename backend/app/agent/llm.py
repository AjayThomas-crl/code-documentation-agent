"""Chat models: DeepSeek first, Gemini as automatic fallback."""

from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool

from app.config import Settings


class LLMUnavailableError(RuntimeError):
    """No chat model is configured. The message is safe to show users."""


@dataclass
class ChatModels:
    primary: BaseChatModel
    fallback: BaseChatModel | None = None

    def with_tools(self, tools: list[BaseTool]) -> Runnable:
        bound = self.primary.bind_tools(tools)
        if self.fallback is None:
            return bound
        return bound.with_fallbacks([self.fallback.bind_tools(tools)])

    def plain(self) -> Runnable:
        if self.fallback is None:
            return self.primary
        return self.primary.with_fallbacks([self.fallback])


def build_chat_models(settings: Settings) -> ChatModels:
    models: list[BaseChatModel] = []
    if settings.deepseek_api_key is not None:
        from langchain_deepseek import ChatDeepSeek

        models.append(
            ChatDeepSeek(
                model=settings.llm_model,
                api_key=settings.deepseek_api_key,
                temperature=settings.llm_temperature,
                max_retries=2,
                # Thinking mode requires sending each step's reasoning back on the next request,
                # which a tool loop through LangChain doesn't do reliably. DeepSeek's own
                # tool-calling example also disables it.
                extra_body={"thinking": {"type": "disabled"}},
            )
        )
    if settings.gemini_api_key is not None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        models.append(
            ChatGoogleGenerativeAI(
                model=settings.llm_fallback_model,
                google_api_key=settings.gemini_api_key,
                temperature=settings.llm_temperature,
                max_retries=1,
            )
        )
    if not models:
        raise LLMUnavailableError(
            "No chat model is configured. Set DEEPSEEK_API_KEY or GEMINI_API_KEY in backend/.env."
        )
    return ChatModels(primary=models[0], fallback=models[1] if len(models) > 1 else None)

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Type, Union

from zope.i18n import translate
from zope.i18nmessageid import Message

from interaktiv.translation import _, logger


class TranslationError(Exception):
    def __init__(
        self,
        message: Union[str, Message],
        status: int = 502,
        code: str = "error",
        values: Optional[Dict[str, str]] = None,
    ) -> None:
        # what the message names, e.g. the language
        self.values = values or {}
        if isinstance(message, Message) and self.values:
            message = Message(message, mapping=self.values)
        # in English, for logs and tests
        super().__init__(translate(message))
        self.message = message
        self.status = status
        # what went wrong, for a front end to react to
        self.code = code

    def translated(self, request: Any) -> str:
        return translate(self.message, context=request)


class TranslationProvider(ABC):
    name: str = ""
    title: str = ""

    def __init__(self, api_key: Optional[str] = None, api_url: Optional[str] = None) -> None:
        # a provider without access data of its own ignores them
        pass

    @abstractmethod
    def translate(self, texts: List[str], target_language: str, source_language: Optional[str] = None) -> List[str]:
        raise NotImplementedError

    @abstractmethod
    def languages(self) -> List[Dict[str, str]]:
        raise NotImplementedError

    @abstractmethod
    def configured(self) -> bool:
        raise NotImplementedError

    def check(self) -> Dict[str, Any]:
        """Whether the service answers with the access it is given; raises TranslationError if not."""
        if not self.configured():
            raise TranslationError(_("The translation service is not configured."), status=503, code="not_configured")

        return {}

    def glossaries(self) -> List[Dict[str, Any]]:
        """The glossaries the service offers; none for a service without glossaries."""
        return []

    def style_rules(self) -> List[Dict[str, Any]]:
        """The style rule lists the service offers; none for a service without style rules."""
        return []

    def translation_memories(self) -> List[Dict[str, Any]]:
        """The translation memories the service offers; none for a service without them."""
        return []

    def style_profiles(self) -> List[Dict[str, Any]]:
        """The style profiles the service offers; none for a service without style profiles."""
        return []

    def translate_texts_by_key(
        self, texts_by_key: Dict[str, List[str]], target_language: str, source_language: Optional[str] = None
    ) -> Dict[str, List[str]]:
        # place for provider specific chunking
        return {key: self.translate(texts, target_language, source_language) for key, texts in texts_by_key.items()}


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: Dict[str, Type[TranslationProvider]] = {}

    def register(self, provider: Type[TranslationProvider]) -> None:
        if not provider.name:
            raise ValueError("A translation provider needs a name.")
        if provider.name in self._providers:
            logger.info("Replacing the %s translation provider.", provider.name)
        self._providers[provider.name] = provider

    def get(self, name: str) -> Optional[Type[TranslationProvider]]:
        return self._providers.get(name)

    def names(self) -> List[str]:
        return sorted(self._providers)

    def titles(self) -> List[Dict[str, str]]:
        return [{"name": name, "title": self._providers[name].title or name} for name in self.names()]


PROVIDERS = ProviderRegistry()

import random
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

from interaktiv.translation import _, logger
from interaktiv.translation.providers.base import PROVIDERS, TranslationError, TranslationProvider
from interaktiv.translation.settings import settings

FREE_API = "https://api-free.deepl.com/v2"
PRO_API = "https://api.deepl.com/v2"
FREE_KEY_SUFFIX = ":fx"

REQUEST_TIMEOUT = 20

# a rate-limited request (429) is retried with a growing delay plus jitter
RETRY_ATTEMPTS = 4
RETRY_BASE_SECONDS = 1.0

# the style rules are kept by a later version of the API than the translation
STYLE_RULES_API_VERSION = "v3"
STYLE_RULES_PAGE_SIZE = 25
STYLE_RULES_MAX_PAGES = 20
STYLE_PROFILES_PAGE_SIZE = 100
STYLE_PROFILES_MAX_PAGES = 10
TRANSLATION_MEMORIES_PAGE_SIZE = 100
TRANSLATION_MEMORIES_MAX_PAGES = 10

# what a translation may send along, in the order it is left out when DeepL refuses the request
CUSTOMIZATIONS = ("context", "style_profile_id", "style_id", "translation_memory_id", "glossary_id")

MAX_TEXTS_PER_REQUEST = 50
MAX_REQUEST_BYTES = 100_000


class DeepLProvider(TranslationProvider):
    name = "deepl"
    title = "DeepL"

    def __init__(self, api_key: Optional[str] = None, api_url: Optional[str] = None) -> None:
        self._api_key = settings().api_key if api_key is None else api_key
        self._api_url = settings().api_url if api_url is None else api_url

    @property
    def api_key(self) -> str:
        return self._api_key

    @property
    def api_url(self) -> str:
        if self._api_url:
            return self._api_url.rstrip("/")

        return FREE_API if self._api_key.endswith(FREE_KEY_SUFFIX) else PRO_API

    def configured(self) -> bool:
        return bool(self._api_key)

    def _base_url(self, version: Optional[str] = None) -> str:
        base = self.api_url
        # the URL names the version it ends with; another one is asked at the same host
        if version and base.endswith("/v2"):
            return f"{base[:-2]}{version}"

        return base

    def _post(self, path: str, payload: Dict) -> Any:
        return self._request("post", path, payload)

    def _get(self, path: str, version: Optional[str] = None) -> Any:
        return self._request("get", path, version=version)

    def _request(self, method: str, path: str, payload: Optional[Dict] = None, version: Optional[str] = None) -> Any:
        if not self.configured():
            raise TranslationError(
                _("No DeepL API key is configured for this site."), status=503, code="not_configured"
            )

        response = None
        for attempt in range(RETRY_ATTEMPTS):
            if attempt:
                delay = RETRY_BASE_SECONDS * (2 ** (attempt - 1)) + random.uniform(0, 1)
                logger.info("DeepL is rate-limiting; retry %s/%s in %.1fs.", attempt, RETRY_ATTEMPTS - 1, delay)
                time.sleep(delay)

            arguments: Dict[str, Any] = {
                "headers": {"Authorization": f"DeepL-Auth-Key {self._api_key}"},
                "timeout": REQUEST_TIMEOUT,
            }
            if method == "post":
                arguments["json"] = payload
            try:
                response = getattr(requests, method)(f"{self._base_url(version)}{path}", **arguments)
            except requests.RequestException as error:
                logger.warning("DeepL is not reachable: %s", error)
                raise TranslationError(_("DeepL is not reachable."), code="unreachable") from error

            if response.status_code != 429:
                break

        if response.status_code == 403:
            raise TranslationError(_("DeepL refused the API key."), status=403, code="key_refused")
        if response.status_code == 456:
            raise TranslationError(_("The DeepL quota for this key is used up."), status=429, code="quota_exceeded")
        if response.status_code == 429:
            raise TranslationError(_("DeepL is rate-limiting this site."), status=429, code="rate_limited")
        if not response.ok:
            logger.warning("DeepL answered %s: %s", response.status_code, response.text[:200])
            raise TranslationError(_("DeepL answered ${status}."), values={"status": str(response.status_code)})

        return response.json()

    def translate(self, texts: List[str], target_language: str, source_language: Optional[str] = None) -> List[str]:
        sendable = [(index, text) for index, text in enumerate(texts) if text.strip()]
        if not sendable:
            return list(texts)

        source = self.normalise_language(source_language, source=True) if source_language else ""
        # source equals target: DeepL detects the real language per text
        if source == self.normalise_language(target_language, source=True):
            source = ""

        customizations = self._customizations(source_language if source else None, target_language)

        result = list(texts)
        for chunk in self._chunked(sendable):
            payload = {
                "text": [text for _index, text in chunk],
                # the variant the site chose for the language, else the code of the site language
                "target_lang": settings().target_variant(target_language) or self.normalise_language(target_language),
                "tag_handling": "html",
            }
            if source:
                payload["source_lang"] = source

            data = self._translated(payload, customizations)
            translated = [entry.get("text", "") for entry in data.get("translations", [])]
            if len(translated) != len(chunk):
                raise TranslationError(_("DeepL answered with a different number of texts."))

            for (index, _text), answer in zip(chunk, translated):
                result[index] = answer

        return result

    @staticmethod
    def _customizations(source_language: Optional[str], target_language: str) -> Dict[str, str]:
        """What a translation names of the account: the style profile, or else glossary and style rules."""
        # DeepL takes a profile only without the single IDs; the profile brings its own
        customizations: Dict[str, str] = {}
        # what the site tells of itself goes along with either
        context = settings().translation_context
        if context:
            customizations["context"] = context

        profile = settings().style_profile_id
        if profile:
            customizations["style_profile_id"] = profile
            return customizations

        # a glossary needs the source language named
        glossary = settings().glossary_id(source_language, target_language) if source_language else None
        if glossary:
            customizations["glossary_id"] = glossary
        style = settings().style_id(target_language)
        if style:
            customizations["style_id"] = style
        # a translation memory is of one source language, as a glossary
        memory = settings().translation_memory_id(source_language, target_language) if source_language else None
        if memory:
            customizations["translation_memory_id"] = memory

        return customizations

    def _translated(self, payload: Dict[str, Any], customizations: Dict[str, str]) -> Any:
        """The answer to a translation; what DeepL refuses of the account is left out, one by one."""
        while True:
            try:
                return self._post("/translate", {**payload, **customizations})
            except TranslationError as error:
                refused = next((name for name in CUSTOMIZATIONS if name in customizations), None)
                if refused is None or error.code != "error":
                    raise
                # an unknown ID, or one of another language: translate without it, also the texts to come
                logger.warning(
                    "DeepL refused the request with %s %s (%s); translating without it.",
                    refused,
                    customizations.pop(refused)[:80],
                    error,
                )

    @staticmethod
    def _chunked(sendable: List[Tuple[int, str]]) -> List[List[Tuple[int, str]]]:
        # chunked by the payload limits; a single text over the size limit raises
        chunks: List[List[Tuple[int, str]]] = []
        chunk: List[Tuple[int, str]] = []
        chunk_bytes = 0
        for index, text in sendable:
            size = len(text.encode("utf-8"))
            if size > MAX_REQUEST_BYTES:
                raise TranslationError(_("One text alone is more than DeepL takes in one request."), status=413)
            if chunk and (len(chunk) == MAX_TEXTS_PER_REQUEST or chunk_bytes + size > MAX_REQUEST_BYTES):
                chunks.append(chunk)
                chunk = []
                chunk_bytes = 0
            chunk.append((index, text))
            chunk_bytes += size
        chunks.append(chunk)

        return chunks

    def translate_texts_by_key(
        self, texts_by_key: Dict[str, List[str]], target_language: str, source_language: Optional[str] = None
    ) -> Dict[str, List[str]]:
        flat: List[str] = []
        counts: Dict[str, int] = {}
        for key, texts in texts_by_key.items():
            counts[key] = len(texts)
            flat.extend(texts)

        translated = self.translate(flat, target_language, source_language)

        result: Dict[str, List[str]] = {}
        consumed = 0
        for key, count in counts.items():
            result[key] = translated[consumed : consumed + count]
            consumed += count

        return result

    def check(self) -> Dict[str, Any]:
        # the usage costs no characters and tells the account
        data = self._post("/usage", {})
        plan = None
        if not self._api_url:
            plan = "free" if self._api_key.endswith(FREE_KEY_SUFFIX) else "pro"

        return {
            "plan": plan,
            "character_count": data.get("character_count"),
            "character_limit": data.get("character_limit"),
        }

    def glossaries(self) -> List[Dict[str, Any]]:
        # the glossaries of the key's account (API v2: one language pair each); costs no characters
        data = self._get("/glossaries")

        return [
            {
                "id": entry.get("glossary_id"),
                "name": entry.get("name", ""),
                "source": (entry.get("source_lang") or "").lower(),
                "target": (entry.get("target_lang") or "").lower(),
                "entries": entry.get("entry_count"),
            }
            for entry in data.get("glossaries", [])
            if entry.get("glossary_id")
        ]

    def style_rules(self) -> List[Dict[str, Any]]:
        # the style rule lists of the key's account, one language each; costs no characters
        rules: List[Dict[str, Any]] = []
        for page in range(STYLE_RULES_MAX_PAGES):
            data = self._get(
                f"/style_rules?page={page}&page_size={STYLE_RULES_PAGE_SIZE}", version=STYLE_RULES_API_VERSION
            )
            entries = data.get("style_rules", []) if isinstance(data, dict) else []
            rules.extend(
                {
                    "id": entry.get("style_id"),
                    "name": entry.get("name", ""),
                    "language": (entry.get("language") or "").lower(),
                }
                for entry in entries
                if entry.get("style_id")
            )
            if len(entries) < STYLE_RULES_PAGE_SIZE:
                break

        return rules

    def translation_memories(self) -> List[Dict[str, Any]]:
        # the translation memories of the key's account, one source language each; costs no characters
        memories: List[Dict[str, Any]] = []
        for page in range(TRANSLATION_MEMORIES_MAX_PAGES):
            data = self._get(
                f"/translation_memories?page={page}&page_size={TRANSLATION_MEMORIES_PAGE_SIZE}",
                version=STYLE_RULES_API_VERSION,
            )
            entries = data.get("translation_memories", []) if isinstance(data, dict) else []
            memories.extend(
                {
                    "id": entry.get("translation_memory_id"),
                    "name": entry.get("name", ""),
                    "source": (entry.get("source_language") or "").lower(),
                    "targets": [target.lower() for target in entry.get("target_languages") or []],
                    "segments": entry.get("segment_count"),
                }
                for entry in entries
                if entry.get("translation_memory_id")
            )
            if len(entries) < TRANSLATION_MEMORIES_PAGE_SIZE:
                break

        return memories

    def style_profiles(self) -> List[Dict[str, Any]]:
        # the style profiles of the key's account, with what each bundles; costs no characters
        profiles: List[Dict[str, Any]] = []
        for page in range(STYLE_PROFILES_MAX_PAGES):
            data = self._get(
                f"/style_profiles?page={page}&page_size={STYLE_PROFILES_PAGE_SIZE}", version=STYLE_RULES_API_VERSION
            )
            entries = data.get("style_profiles", []) if isinstance(data, dict) else []
            profiles.extend(
                {
                    "id": entry.get("style_profile_id"),
                    "name": entry.get("name", ""),
                    "description": entry.get("description", ""),
                    "glossaries": len(entry.get("glossary_ids") or []),
                    "style_rules": len(entry.get("style_rule_ids") or []),
                    "translation_memories": len(entry.get("translation_memory_ids") or []),
                }
                for entry in entries
                if entry.get("style_profile_id")
            )
            if len(entries) < STYLE_PROFILES_PAGE_SIZE:
                break

        return profiles

    def languages(self) -> List[Dict[str, str]]:
        if not self.configured():
            return []

        try:
            data = self._get("/languages?type=target")
        except TranslationError:
            return []

        return [
            {"code": entry["language"], "title": entry.get("name", entry["language"])}
            for entry in data
            if entry.get("language")
        ]

    @staticmethod
    def normalise_language(language: str, source: bool = False) -> str:
        code = (language or "").replace("_", "-").upper()
        if source:
            return code.split("-")[0]

        return code


PROVIDERS.register(DeepLProvider)

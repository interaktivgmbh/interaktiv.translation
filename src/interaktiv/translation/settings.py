from typing import Any, List, Optional, Dict

import plone.api as api
from plone.registry.interfaces import IRegistry
from zope.component import getUtility
from zope.interface.interfaces import ComponentLookupError

from interaktiv.translation import logger
from interaktiv.translation.helpers.encryption import UnreadableSecret, decrypt, encryption_status
from interaktiv.translation.helpers.field_selection import (
    ALWAYS_FIELDS,
    COPIED_FIELDS,
    EXCLUDED_FIELDS,
    LINK_FIELDS,
    FieldRules,
)
from interaktiv.translation.helpers.metadata import parse_metadata_mapping
from interaktiv.translation.registry.translation import (
    DEFAULT_BLOCK_LINK_FIELDS,
    DEFAULT_BLOCK_TEXT_KEYS,
    DEFAULT_EXCLUDED_TYPES,
    ITranslationSettings,
    base_language,
)


class Settings:
    def __init__(self, records: Optional[Any] = None) -> None:
        self._records = records if records is not None else self._records_from_site()

    @staticmethod
    def _records_from_site() -> Optional[Any]:
        try:
            return getUtility(IRegistry).forInterface(ITranslationSettings, check=False)
        except ComponentLookupError:
            return None

    def _get(self, name: str, default: Any = None) -> Any:
        return getattr(self._records, name, default) or default

    @property
    def provider(self) -> str:
        return self._get("provider", "deepl")

    @property
    def api_key(self) -> str:
        # stored encrypted, see helpers/encryption.py
        try:
            return decrypt(self._get("api_key", ""))
        except UnreadableSecret as error:
            logger.error("The stored API key cannot be read: %s Enter it again.", error)
            return ""

    @property
    def api_key_status(self) -> Dict[str, Any]:
        return encryption_status(self._get("api_key", ""))

    @property
    def api_url(self) -> str:
        return self._get("api_url", "")

    @property
    def default_source_language(self) -> Optional[str]:
        # content that names no language of its own is taken to be in the site's default language
        try:
            return api.portal.get_default_language() or None
        except (ComponentLookupError, KeyError):
            return None

    @property
    def target_languages(self) -> List[str]:
        return list(self._get("target_languages", []))

    @property
    def link_fields(self) -> List[str]:
        return self._field_list("link_fields", LINK_FIELDS)

    @property
    def block_link_fields(self) -> List[str]:
        return list(self._get("block_link_fields", DEFAULT_BLOCK_LINK_FIELDS))

    @property
    def block_text_keys(self) -> List[str]:
        return list(self._get("block_text_keys", DEFAULT_BLOCK_TEXT_KEYS))

    @property
    def excluded_types(self) -> List[str]:
        # an empty list means "translate every type" and must not fall back to the default
        if self._records is None:
            return list(DEFAULT_EXCLUDED_TYPES)

        return list(getattr(self._records, "excluded_types", None) or [])

    def _field_list(self, name: str, default: tuple) -> List[str]:
        # an emptied list means "none" and must not fall back to the default
        if self._records is None:
            return list(default)

        value = getattr(self._records, name, None)
        return list(default) if value is None else list(value)

    @property
    def excluded_fields(self) -> List[str]:
        return self._field_list("excluded_fields", EXCLUDED_FIELDS)

    @property
    def always_fields(self) -> List[str]:
        return self._field_list("always_fields", ALWAYS_FIELDS)

    @property
    def copied_fields(self) -> List[str]:
        return self._field_list("copied_fields", COPIED_FIELDS)

    @property
    def field_rules(self) -> FieldRules:
        return FieldRules(
            excluded=tuple(self.excluded_fields),
            always=tuple(self.always_fields),
            copied=tuple(self.copied_fields),
            links=tuple(self.link_fields),
        )

    @property
    def target_variants(self) -> List[str]:
        return [variant for variant in self._get("target_variants", []) if isinstance(variant, str)]

    def target_variant(self, target_language: str) -> Optional[str]:
        """The variant chosen for the language of a target language: en, en-au and en-gb share one."""
        base = base_language(target_language)
        for variant in self.target_variants:
            if base and base_language(variant) == base:
                return variant

        return None

    def glossary_id(self, source_language: Optional[str], target_language: str) -> Optional[str]:
        """The glossary of a direction: only from the site's default language, as the control panel offers it."""
        default = self.default_source_language
        if not source_language or not default or source_language.lower() != default.lower():
            return None

        return self._id_of_target("glossary_ids", target_language)

    def translation_memory_id(self, source_language: Optional[str], target_language: str) -> Optional[str]:
        """The translation memory of a direction: only from the site's default language, as a glossary."""
        default = self.default_source_language
        if not source_language or not default or source_language.lower() != default.lower():
            return None

        return self._id_of_target("translation_memory_ids", target_language)

    def _id_of_target(self, record: str, target_language: str) -> Optional[str]:
        ids = self._get(record, {})
        if not isinstance(ids, dict):
            return None
        target = (target_language or "").lower()
        for language, value in ids.items():
            if language.lower() == target and isinstance(value, str) and value.strip():
                return value.strip()

        return None

    @property
    def style_profile_id(self) -> str:
        """The style profile of the site; with one, glossaries and style rules are not named singly."""
        profile = self._get("style_profile_id", "")

        return profile.strip() if isinstance(profile, str) else ""

    @property
    def translation_context(self) -> str:
        """What the site tells the service of itself, to translate its texts by."""
        context = self._get("translation_context", "")

        return context.strip() if isinstance(context, str) else ""

    def style_id(self, target_language: str) -> Optional[str]:
        """The style rule list of a target language, whatever language is translated from."""
        styles = self._get("style_ids", {})
        if not isinstance(styles, dict):
            return None
        target = (target_language or "").lower()
        for language, style in styles.items():
            if language.lower() == target and isinstance(style, str) and style.strip():
                return style.strip()

        return None

    @property
    def metadata_selection(self) -> Dict[str, Any]:
        selection = self._get("metadata_selection", {})
        return selection if isinstance(selection, dict) else {}

    @property
    def mapped_fields(self) -> List[str]:
        mapping = self._get("metadata_mapping_table", {})
        return [field_id for field_id, rows in mapping.items() if rows] if isinstance(mapping, dict) else []

    def get_metadata_mapping(self, source_language: str, target_language: str) -> Dict[str, Dict[str, str]]:
        # {field_id: {source_value: target_value}}
        return parse_metadata_mapping(self._get("metadata_mapping_table", {}), source_language, target_language)


def settings() -> Settings:
    return Settings()

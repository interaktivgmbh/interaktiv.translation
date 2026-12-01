from typing import Any, Dict

from Acquisition import aq_base
from interaktiv.translation.providers.base import TranslationError
from interaktiv.translation.storage import TranslationStorage, content_language
from interaktiv.translation.storage import translation_status
from interaktiv.translation.translator import provider
from interaktiv.translation.vocabularies.translation import site_languages
from plone.restapi.services import Service
from zope.component import getUtility
from zope.i18n import translate
from zope.schema.interfaces import IVocabularyFactory


class TranslateGet(Service):
    def reply(self) -> Dict[str, Any]:
        try:
            current = provider()
        except TranslationError:
            current = None

        factory = getUtility(IVocabularyFactory, name="interaktiv.translation.TargetLanguages")
        machine_languages = [term.value for term in factory(self.context)]

        storage = TranslationStorage(self.context, self.request)
        own_language = content_language(self.context)
        if storage.multilingual:
            # every language of the site can be translated into, by hand at least
            codes = [code for code in site_languages() if code != own_language]
        else:
            codes = machine_languages

        translations: Dict[str, Dict[str, Any]] = {}
        for code in codes:
            sibling = storage.existing_translation(code)
            if sibling is not None and aq_base(sibling) is not aq_base(self.context):
                translations[code] = self._language_entry(sibling, storage)
            else:
                translations[code] = {"url": None, "status": None, "working_copy": None}

        if own_language:
            translations[own_language] = self._language_entry(self.context, storage)

        baseline = storage.baseline()
        working_copy = storage.open_working_copy
        refusal = storage.content_refusal

        return {
            "configured": bool(current and current.configured()),
            "provider": current.name if current else None,
            "languages": [{"code": code, "title": code, "machine": code in machine_languages} for code in codes],
            "working_copies_enabled": storage.uses_working_copies(self.context),
            "translations": translations,
            "is_working_copy": baseline is not None,
            "translatable": refusal is None,
            "manual_translatable": not (storage.has_no_language or storage.is_untranslatable),
            "refusal": {"code": refusal.code, "message": translate(refusal.message, context=self.request)}
            if refusal is not None
            else None,
            "baseline_url": baseline.absolute_url() if baseline is not None else None,
            "working_copy_url": working_copy.absolute_url() if working_copy is not None else None,
        }

    @staticmethod
    def _language_entry(content: Any, storage: TranslationStorage) -> Dict[str, Any]:
        entry: Dict[str, Any] = {
            "url": content.absolute_url(),
            "status": translation_status(content),
            "working_copy": None,
        }
        working_copy = storage.working_copy_of(content)
        if working_copy is not None:
            entry["working_copy"] = {
                "url": working_copy.absolute_url(),
                "status": translation_status(working_copy),
            }

        return entry

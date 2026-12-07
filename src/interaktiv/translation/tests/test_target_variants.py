from unittest import TestCase as UnitTestCase
from unittest import mock

from plone.registry.interfaces import IRegistry
from zope.component import getUtility, queryUtility
from zope.interface import Invalid
from zope.schema.interfaces import IVocabularyFactory

from interaktiv.translation.registry.translation import (
    ITranslationSettings,
    base_language,
    validate_target_variants,
)
from interaktiv.translation.settings import Settings
from interaktiv.translation.testing import INTERAKTIV_TRANSLATION_INTEGRATION_TESTING, TestCase
from interaktiv.translation.vocabularies import translation as vocabularies

LANGUAGES = [
    {"code": "DE", "title": "German"},
    {"code": "EN-GB", "title": "English (British)"},
    {"code": "EN-US", "title": "English (American)"},
    {"code": "PT-BR", "title": "Portuguese (Brazilian)"},
]


def _provider(languages):
    provider = mock.Mock()
    provider.languages.return_value = languages

    return mock.Mock(return_value=provider)


class TestBaseLanguage(UnitTestCase):
    def test_base_language__is_the_language_without_its_variant(self):
        for code, expected in (("EN-GB", "en"), ("en_au", "en"), ("de", "de"), ("ZH-HANS", "zh"), ("", "")):
            with self.subTest(code=code):
                # do it
                base = base_language(code)

                # postcondition
                self.assertEqual(base, expected)


class TestValidateTargetVariants(UnitTestCase):
    def test_validate__takes_one_variant_per_language(self):
        # do it
        nothing = validate_target_variants([])
        missing = validate_target_variants(None)
        two_languages = validate_target_variants(["EN-GB", "PT-BR"])

        # postcondition
        self.assertTrue(nothing)
        self.assertTrue(missing)
        self.assertTrue(two_languages)

    def test_validate__refuses_two_variants_of_one_language(self):
        # do it
        with self.assertRaises(Invalid) as caught:
            validate_target_variants(["EN-GB", "PT-BR", "EN-US"])

        # postcondition
        self.assertIn("EN-GB", str(caught.exception))
        self.assertIn("EN-US", str(caught.exception))


class TestSettingsTargetVariant(UnitTestCase):
    def _settings(self, variants):
        return Settings(records=mock.Mock(target_variants=variants))

    def test_target_variant__counts_for_every_site_language_of_its_language(self):
        # setup
        current = self._settings(["EN-GB", "PT-BR"])

        for language in ("en", "EN", "en-au", "en_us", "en-gb"):
            with self.subTest(language=language):
                # do it
                variant = current.target_variant(language)

                # postcondition
                self.assertEqual(variant, "EN-GB")

    def test_target_variant__is_none_where_nothing_is_chosen_for_the_language(self):
        # do it
        other_language = self._settings(["EN-GB"]).target_variant("fr")
        nothing_chosen = self._settings([]).target_variant("en")
        no_record = self._settings(None).target_variant("en")
        no_language = self._settings(["EN-GB"]).target_variant("")

        # postcondition
        self.assertIsNone(other_language)
        self.assertIsNone(nothing_chosen)
        self.assertIsNone(no_record)
        self.assertIsNone(no_language)


class TestTargetVariantsVocabulary(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.registry = getUtility(IRegistry)
        self.record = f"{ITranslationSettings.__identifier__}.target_variants"
        vocabularies._variants_cache.clear()
        self.addCleanup(vocabularies._variants_cache.clear)

    def _vocabulary(self, languages):
        factory = queryUtility(IVocabularyFactory, name="interaktiv.translation.TargetVariants")
        with mock.patch.object(vocabularies.PROVIDERS, "get", return_value=_provider(languages)):
            return factory(self.portal)

    def test_vocabulary__offers_the_variants_the_service_names(self):
        # do it
        vocabulary = self._vocabulary(LANGUAGES)

        # postcondition
        self.assertEqual([term.value for term in vocabulary], ["EN-GB", "EN-US", "PT-BR"])
        self.assertEqual(vocabulary.getTerm("EN-GB").title, "English (British)")

    def test_vocabulary__keeps_what_is_stored_while_the_service_cannot_be_asked(self):
        # setup
        self._vocabulary(LANGUAGES)
        self.registry[self.record] = ["EN-GB"]
        vocabularies._variants_cache.clear()

        # do it
        vocabulary = self._vocabulary([])

        # postcondition
        self.assertEqual([term.value for term in vocabulary], ["EN-GB"])

    def test_vocabulary__is_empty_without_a_service_and_without_a_choice(self):
        # do it
        vocabulary = self._vocabulary([])

        # postcondition
        self.assertEqual(list(vocabulary), [])

    def test_vocabulary__asks_the_service_once_in_a_while(self):
        # setup
        factory = queryUtility(IVocabularyFactory, name="interaktiv.translation.TargetVariants")
        provider = _provider(LANGUAGES)

        # do it
        with mock.patch.object(vocabularies.PROVIDERS, "get", return_value=provider):
            factory(self.portal)
            factory(self.portal)

        # postcondition
        self.assertEqual(provider.return_value.languages.call_count, 1)

    def test_vocabulary__asks_again_after_an_empty_answer(self):
        # setup
        factory = queryUtility(IVocabularyFactory, name="interaktiv.translation.TargetVariants")
        provider = _provider([])

        # do it
        with mock.patch.object(vocabularies.PROVIDERS, "get", return_value=provider):
            factory(self.portal)
            factory(self.portal)

        # postcondition
        self.assertEqual(provider.return_value.languages.call_count, 2)

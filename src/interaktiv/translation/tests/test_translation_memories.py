from unittest import TestCase as UnitTestCase
from unittest import mock

import transaction
from plone.app.testing import SITE_OWNER_NAME, SITE_OWNER_PASSWORD

from interaktiv.translation.providers.base import TranslationError
from interaktiv.translation.providers.deepl import TRANSLATION_MEMORIES_PAGE_SIZE, DeepLProvider
from interaktiv.translation.providers.mock import MockProvider
from interaktiv.translation.settings import Settings
from interaktiv.translation.testing import (
    INTERAKTIV_TRANSLATION_FUNCTIONAL_TESTING,
    RelativeSession,
    TestCase,
)
from interaktiv.translation.tests.test_integration import _records
from interaktiv.translation.tests.test_providers import _response
from interaktiv.translation.tests.test_services_connection_post import _answer

TRANSLATED = {"translations": [{"text": "Text B"}]}
TRANSLATION_MEMORIES = {
    "translation_memories": [
        {
            "translation_memory_id": "memory-id-a",
            "name": "memory-name-a",
            "source_language": "de",
            "target_languages": ["en", "FR"],
            "segment_count": 42,
        },
        {"translation_memory_id": "memory-id-b", "name": "memory-name-b", "source_language": "EN"},
        {"name": "memory-name-without-id"},
    ],
    "total_count": 3,
}
LISTED = [
    {"id": "memory-id-a", "name": "memory-name-a", "source": "de", "targets": ["en", "fr"], "segments": 42},
    {"id": "memory-id-b", "name": "memory-name-b", "source": "en", "targets": [], "segments": None},
]


class TestTranslationMemoryId(UnitTestCase):
    def _settings(self, memories, default="de"):
        settings = Settings(records=mock.Mock(translation_memory_ids=memories))
        patcher = mock.patch.object(Settings, "default_source_language", new_callable=mock.PropertyMock)
        patcher.start().return_value = default
        self.addCleanup(patcher.stop)

        return settings

    def test_translation_memory_id__names_the_memory_of_the_direction_from_the_default_language(self):
        # setup
        settings = self._settings({"en": "memory-a", "fr": " memory-b "})

        # do it
        memory_en = settings.translation_memory_id("de", "EN")
        memory_fr = settings.translation_memory_id("DE", "fr")

        # postcondition
        self.assertEqual(memory_en, "memory-a")
        self.assertEqual(memory_fr, "memory-b")

    def test_translation_memory_id__names_none_from_another_language(self):
        # setup
        settings = self._settings({"en": "memory-a"})

        # do it
        from_fr = settings.translation_memory_id("fr", "en")
        without_source = settings.translation_memory_id(None, "en")

        # postcondition
        self.assertIsNone(from_fr)
        self.assertIsNone(without_source)

    def test_translation_memory_id__names_none_for_a_direction_without_one(self):
        # do it
        blank = self._settings({"en": " "}).translation_memory_id("de", "en")
        missing = self._settings({"en": "memory-a"}).translation_memory_id("de", "fr")
        no_record = self._settings(None).translation_memory_id("de", "en")

        # postcondition
        self.assertIsNone(blank)
        self.assertIsNone(missing)
        self.assertIsNone(no_record)


class TestDeepLTranslationMemory(UnitTestCase):
    def setUp(self):
        self.settings = mock.Mock()
        self.settings.glossary_id.return_value = None
        self.settings.style_id.return_value = None
        self.settings.target_variant.return_value = None
        self.settings.api_url = ""
        self.settings.style_profile_id = ""
        self.settings.translation_context = ""
        self.settings.translation_memory_id.side_effect = lambda source, target: "memory-a" if source == "de" else None
        patcher = mock.patch("interaktiv.translation.providers.deepl.settings", return_value=self.settings)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_translate__sends_the_memory_of_the_direction(self):
        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["translation_memory_id"], "memory-a")
        self.assertNotIn("translation_memory_threshold", payload)

    def test_translate__sends_no_memory_from_another_language(self):
        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "de", "en")

        # postcondition
        self.assertNotIn("translation_memory_id", post.call_args.kwargs["json"])

    def test_translate__sends_no_memory_without_a_source_language(self):
        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en")

        # postcondition
        self.assertNotIn("translation_memory_id", post.call_args.kwargs["json"])

    def test_translate__sends_memory_glossary_and_style_rules_together(self):
        # setup
        self.settings.glossary_id.return_value = "glossary-a"
        self.settings.style_id.return_value = "style-a"

        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        payload = post.call_args.kwargs["json"]
        self.assertEqual(
            (payload["translation_memory_id"], payload["glossary_id"], payload["style_id"]),
            ("memory-a", "glossary-a", "style-a"),
        )

    def test_translate__goes_on_without_a_memory_deepl_refuses_and_keeps_the_glossary(self):
        # setup
        self.settings.glossary_id.return_value = "glossary-a"
        answers = [_response(status=404, payload={}), _response(payload=TRANSLATED)]

        # do it
        with mock.patch("requests.post", side_effect=answers) as post:
            result = DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(result, ["Text B"])
        retried = post.call_args_list[1].kwargs["json"]
        self.assertNotIn("translation_memory_id", retried)
        self.assertEqual(retried["glossary_id"], "glossary-a")

    def test_translate__fails_for_a_refused_key_memory_or_not(self):
        # do it
        with mock.patch("requests.post", return_value=_response(status=403, payload={})) as post:
            with self.assertRaises(TranslationError):
                DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(post.call_count, 1)

    def test_translation_memories__reads_the_memories_of_the_account(self):
        # do it
        with mock.patch("requests.get", return_value=_response(payload=TRANSLATION_MEMORIES)) as get:
            memories = DeepLProvider(api_key="abc").translation_memories()

        # postcondition
        self.assertEqual(memories, LISTED)
        self.assertEqual(get.call_count, 1)
        self.assertTrue(get.call_args.args[0].startswith("https://api.deepl.com/v3/translation_memories?"))

    def test_translation_memories__reads_page_after_page(self):
        # setup
        full = {
            "translation_memories": [
                {"translation_memory_id": f"memory-id-{n}"} for n in range(TRANSLATION_MEMORIES_PAGE_SIZE)
            ]
        }
        last = {"translation_memories": [{"translation_memory_id": "memory-id-last"}]}

        # do it
        with mock.patch("requests.get", side_effect=[_response(payload=full), _response(payload=last)]) as get:
            memories = DeepLProvider(api_key="abc").translation_memories()

        # postcondition
        self.assertEqual(len(memories), TRANSLATION_MEMORIES_PAGE_SIZE + 1)
        self.assertIn("page=1", get.call_args_list[1].args[0])


class TestTranslationMemoriesPost(TestCase):
    layer = INTERAKTIV_TRANSLATION_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        _records().api_key = "key-value-a"
        transaction.commit()
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def _list(self, **form):
        return self.api_session.post("/@translation-memories", json=form)

    def test_post__is_for_site_managers_only(self):
        # setup
        self.api_session.auth = None

        # do it
        response = self._list()

        # postcondition
        self.assertEqual(response.status_code, 401)

    def test_post__lists_the_translation_memories_of_the_account(self):
        # do it
        with mock.patch("requests.get", return_value=_answer(**TRANSLATION_MEMORIES)):
            response = self._list()

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "provider": "DeepL", "translation_memories": LISTED})

    def test_post__tells_a_refused_key(self):
        # do it
        with mock.patch("requests.get", return_value=_answer(403)):
            response = self._list()

        # postcondition
        self.assertFalse(response.json()["ok"])
        self.assertEqual(response.json()["code"], "key_refused")

    def test_post__lists_none_for_a_provider_without_translation_memories(self):
        # do it
        response = self._list(provider="mock", api_key="")

        # postcondition
        self.assertEqual(response.json(), {"ok": True, "provider": MockProvider.title, "translation_memories": []})

    def test_patch__accepts_translation_memory_ids_per_target_language(self):
        # do it
        response = self.api_session.patch(
            "/@controlpanels/translation", json={"translation_memory_ids": {"en": "memory-id-a"}}
        )

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(_records().translation_memory_ids, {"en": "memory-id-a"})

    def test_get__names_the_widget_of_the_translation_memories(self):
        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        field = response.json()["schema"]["properties"]["translation_memory_ids"]
        self.assertEqual(field["widget"], "translation_memory_ids")

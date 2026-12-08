from unittest import TestCase as UnitTestCase
from unittest import mock

import requests
import transaction
from plone.app.testing import SITE_OWNER_NAME, SITE_OWNER_PASSWORD

from interaktiv.translation.providers.base import TranslationError
from interaktiv.translation.providers.deepl import STYLE_RULES_PAGE_SIZE, DeepLProvider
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
STYLE_RULES = {
    "style_rules": [
        {"style_id": "style-id-a", "name": "style-name-a", "language": "en", "version": 1},
        {"style_id": "style-id-b", "name": "style-name-b", "language": "EN-GB"},
        {"name": "style-name-without-id"},
    ]
}


class TestStyleId(UnitTestCase):
    def _settings(self, styles):
        return Settings(records=mock.Mock(style_ids=styles))

    def test_style_id__names_the_style_rules_of_the_target_language(self):
        # setup
        settings = self._settings({"en": "style-a", "fr": " style-b "})

        # do it
        style_en = settings.style_id("EN")
        style_fr = settings.style_id("fr")

        # postcondition
        self.assertEqual(style_en, "style-a")
        self.assertEqual(style_fr, "style-b")

    def test_style_id__names_none_for_a_language_without_one(self):
        # do it
        blank = self._settings({"en": " "}).style_id("en")
        missing = self._settings({"en": "style-a"}).style_id("fr")
        no_record = self._settings(None).style_id("en")
        no_language = self._settings({"en": "style-a"}).style_id("")

        # postcondition
        self.assertIsNone(blank)
        self.assertIsNone(missing)
        self.assertIsNone(no_record)
        self.assertIsNone(no_language)


class TestDeepLStyleRules(UnitTestCase):
    def setUp(self):
        self.settings = mock.Mock()
        self.settings.glossary_id.return_value = None
        self.settings.translation_memory_id.return_value = None
        self.settings.target_variant.return_value = None
        self.settings.api_url = ""
        self.settings.style_profile_id = ""
        self.settings.translation_context = ""
        self.settings.style_id.side_effect = lambda target: "style-a" if target == "en" else None
        patcher = mock.patch("interaktiv.translation.providers.deepl.settings", return_value=self.settings)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_translate__sends_the_style_rules_of_the_target_language(self):
        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(post.call_args.kwargs["json"]["style_id"], "style-a")

    def test_translate__sends_the_style_rules_whatever_language_is_translated_from(self):
        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en")

        # postcondition
        self.assertEqual(post.call_args.kwargs["json"]["style_id"], "style-a")

    def test_translate__sends_no_style_rules_for_a_language_without(self):
        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "fr", "de")

        # postcondition
        self.assertNotIn("style_id", post.call_args.kwargs["json"])

    def test_translate__sends_glossary_and_style_rules_together(self):
        # setup
        self.settings.glossary_id.return_value = "glossary-a"

        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        payload = post.call_args.kwargs["json"]
        self.assertEqual((payload["glossary_id"], payload["style_id"]), ("glossary-a", "style-a"))

    def test_translate__goes_on_without_style_rules_deepl_refuses_and_keeps_the_glossary(self):
        # setup
        self.settings.glossary_id.return_value = "glossary-a"
        answers = [_response(status=400, payload={}), _response(payload=TRANSLATED)]

        # do it
        with mock.patch("requests.post", side_effect=answers) as post:
            result = DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(result, ["Text B"])
        retried = post.call_args_list[1].kwargs["json"]
        self.assertNotIn("style_id", retried)
        self.assertEqual(retried["glossary_id"], "glossary-a")

    def test_translate__goes_on_without_both_when_deepl_still_refuses(self):
        # setup
        self.settings.glossary_id.return_value = "glossary-a"
        answers = [_response(status=400, payload={}), _response(status=400, payload={}), _response(payload=TRANSLATED)]

        # do it
        with mock.patch("requests.post", side_effect=answers) as post:
            result = DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(result, ["Text B"])
        last = post.call_args_list[2].kwargs["json"]
        self.assertNotIn("style_id", last)
        self.assertNotIn("glossary_id", last)

    def test_translate__fails_when_deepl_refuses_the_plain_request_too(self):
        # do it
        with mock.patch("requests.post", return_value=_response(status=400, payload={})) as post:
            with self.assertRaises(TranslationError):
                DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(post.call_count, 2)

    def test_translate__fails_for_a_refused_key_style_rules_or_not(self):
        # do it
        with mock.patch("requests.post", return_value=_response(status=403, payload={})) as post:
            with self.assertRaises(TranslationError):
                DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(post.call_count, 1)

    def test_style_rules__reads_the_lists_of_the_account(self):
        # do it
        with mock.patch("requests.get", return_value=_response(payload=STYLE_RULES)) as get:
            rules = DeepLProvider(api_key="abc").style_rules()

        # postcondition
        self.assertEqual(
            rules,
            [
                {"id": "style-id-a", "name": "style-name-a", "language": "en"},
                {"id": "style-id-b", "name": "style-name-b", "language": "en-gb"},
            ],
        )
        self.assertEqual(get.call_count, 1)
        self.assertTrue(get.call_args.args[0].startswith("https://api.deepl.com/v3/style_rules?"))

    def test_style_rules__asks_the_free_host_for_a_free_key(self):
        # do it
        with mock.patch("requests.get", return_value=_response(payload={"style_rules": []})) as get:
            DeepLProvider(api_key="abc:fx").style_rules()

        # postcondition
        self.assertTrue(get.call_args.args[0].startswith("https://api-free.deepl.com/v3/style_rules?"))

    def test_style_rules__asks_a_url_of_the_sites_own_as_it_is(self):
        # do it
        with mock.patch("requests.get", return_value=_response(payload={"style_rules": []})) as get:
            DeepLProvider(api_key="abc", api_url="https://proxy.example.org/deepl").style_rules()

        # postcondition
        self.assertTrue(get.call_args.args[0].startswith("https://proxy.example.org/deepl/style_rules?"))

    def test_style_rules__reads_page_after_page(self):
        # setup
        full = {"style_rules": [{"style_id": f"style-id-{n}", "language": "en"} for n in range(STYLE_RULES_PAGE_SIZE)]}
        last = {"style_rules": [{"style_id": "style-id-last", "language": "en"}]}

        # do it
        with mock.patch("requests.get", side_effect=[_response(payload=full), _response(payload=last)]) as get:
            rules = DeepLProvider(api_key="abc").style_rules()

        # postcondition
        self.assertEqual(len(rules), STYLE_RULES_PAGE_SIZE + 1)
        self.assertIn("page=0", get.call_args_list[0].args[0])
        self.assertIn("page=1", get.call_args_list[1].args[0])


class TestStyleRulesPost(TestCase):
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
        return self.api_session.post("/@translation-style-rules", json=form)

    def test_post__is_for_site_managers_only(self):
        # setup
        self.api_session.auth = None

        # do it
        response = self._list()

        # postcondition
        self.assertEqual(response.status_code, 401)

    def test_post__lists_the_style_rules_of_the_account(self):
        # do it
        with mock.patch("requests.get", return_value=_answer(**STYLE_RULES)):
            response = self._list()

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "ok": True,
                "provider": "DeepL",
                "style_rules": [
                    {"id": "style-id-a", "name": "style-name-a", "language": "en"},
                    {"id": "style-id-b", "name": "style-name-b", "language": "en-gb"},
                ],
            },
        )

    def test_post__tells_a_refused_key(self):
        # do it
        with mock.patch("requests.get", return_value=_answer(403)):
            response = self._list()

        # postcondition
        self.assertFalse(response.json()["ok"])
        self.assertEqual(response.json()["code"], "key_refused")

    def test_post__tells_an_unreachable_service(self):
        # do it
        with mock.patch("requests.get", side_effect=requests.ConnectionError("no route")):
            response = self._list()

        # postcondition
        self.assertEqual(response.json()["code"], "unreachable")

    def test_post__lists_none_for_a_provider_without_style_rules(self):
        # do it
        response = self._list(provider="mock", api_key="")

        # postcondition
        self.assertEqual(response.json(), {"ok": True, "provider": MockProvider.title, "style_rules": []})

    def test_patch__accepts_style_rule_ids_per_target_language(self):
        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"style_ids": {"en": "style-id-a"}})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(_records().style_ids, {"en": "style-id-a"})

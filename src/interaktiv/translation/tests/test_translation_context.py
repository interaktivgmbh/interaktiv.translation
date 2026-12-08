from unittest import TestCase as UnitTestCase
from unittest import mock

import transaction
from plone.app.testing import SITE_OWNER_NAME, SITE_OWNER_PASSWORD

from interaktiv.translation.providers.base import TranslationError
from interaktiv.translation.providers.deepl import DeepLProvider
from interaktiv.translation.settings import Settings
from interaktiv.translation.testing import (
    INTERAKTIV_TRANSLATION_FUNCTIONAL_TESTING,
    RelativeSession,
    TestCase,
)
from interaktiv.translation.tests.test_integration import _records
from interaktiv.translation.tests.test_providers import _response

TRANSLATED = {"translations": [{"text": "Text B"}]}


class TestTranslationContext(UnitTestCase):
    def test_translation_context__is_the_text_of_the_site(self):
        # do it
        context = Settings(records=mock.Mock(translation_context=" Context A \n")).translation_context

        # postcondition
        self.assertEqual(context, "Context A")

    def test_translation_context__is_empty_without_one(self):
        # do it
        blank = Settings(records=mock.Mock(translation_context=" \n ")).translation_context
        no_record = Settings(records=mock.Mock(translation_context=None)).translation_context

        # postcondition
        self.assertEqual(blank, "")
        self.assertEqual(no_record, "")


class TestDeepLContext(UnitTestCase):
    def setUp(self):
        self.settings = mock.Mock()
        self.settings.glossary_id.return_value = None
        self.settings.translation_memory_id.return_value = None
        self.settings.style_id.return_value = None
        self.settings.target_variant.return_value = None
        self.settings.api_url = ""
        self.settings.style_profile_id = ""
        self.settings.translation_context = "Context A"
        patcher = mock.patch("interaktiv.translation.providers.deepl.settings", return_value=self.settings)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_translate__sends_the_context_of_the_site(self):
        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            result = DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["context"], "Context A")
        self.assertEqual(payload["text"], ["Text A"])
        self.assertEqual(result, ["Text B"])

    def test_translate__sends_no_context_without_one(self):
        # setup
        self.settings.translation_context = ""

        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertNotIn("context", post.call_args.kwargs["json"])

    def test_translate__sends_the_context_with_a_style_profile(self):
        # setup
        self.settings.style_profile_id = "profile-a"

        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        payload = post.call_args.kwargs["json"]
        self.assertEqual((payload["context"], payload["style_profile_id"]), ("Context A", "profile-a"))

    def test_translate__sends_the_context_with_glossary_and_style_rules(self):
        # setup
        self.settings.glossary_id.return_value = "glossary-a"
        self.settings.style_id.return_value = "style-a"

        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        payload = post.call_args.kwargs["json"]
        self.assertEqual(
            (payload["context"], payload["glossary_id"], payload["style_id"]), ("Context A", "glossary-a", "style-a")
        )

    def test_translate__leaves_the_context_out_first_when_deepl_refuses(self):
        # setup
        self.settings.glossary_id.return_value = "glossary-a"
        answers = [_response(status=400, payload={}), _response(payload=TRANSLATED)]

        # do it
        with mock.patch("requests.post", side_effect=answers) as post:
            result = DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(result, ["Text B"])
        retried = post.call_args_list[1].kwargs["json"]
        self.assertNotIn("context", retried)
        self.assertEqual(retried["glossary_id"], "glossary-a")

    def test_translate__fails_for_a_refused_key_context_or_not(self):
        # do it
        with mock.patch("requests.post", return_value=_response(status=403, payload={})) as post:
            with self.assertRaises(TranslationError):
                DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(post.call_count, 1)


class TestContextControlPanel(TestCase):
    layer = INTERAKTIV_TRANSLATION_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def test_get__offers_the_context_as_a_text_of_several_lines(self):
        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        field = response.json()["schema"]["properties"]["translation_context"]
        self.assertEqual(field["widget"], "textarea")
        self.assertFalse(response.json()["data"]["translation_context"])

    def test_patch__stores_the_context(self):
        # do it
        response = self.api_session.patch(
            "/@controlpanels/translation", json={"translation_context": "Context A\nContext B"}
        )

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(_records().translation_context, "Context A\nContext B")

    def test_patch__accepts_an_emptied_context(self):
        # setup
        _records().translation_context = "Context A"
        transaction.commit()

        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"translation_context": None})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertFalse(_records().translation_context)

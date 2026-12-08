from unittest import TestCase as UnitTestCase
from unittest import mock

import transaction
from plone.app.testing import SITE_OWNER_NAME, SITE_OWNER_PASSWORD

from interaktiv.translation.providers.base import TranslationError
from interaktiv.translation.providers.deepl import STYLE_PROFILES_PAGE_SIZE, DeepLProvider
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
STYLE_PROFILES = {
    "style_profiles": [
        {
            "style_profile_id": "profile-id-a",
            "name": "profile-name-a",
            "description": "profile-description-a",
            "glossary_ids": ["glossary-id-a", "glossary-id-b"],
            "style_rule_ids": ["style-id-a"],
            "translation_memory_ids": [],
            "glossary_priority_order_enabled": True,
        },
        {"style_profile_id": "profile-id-b", "name": "profile-name-b"},
        {"name": "profile-name-without-id"},
    ],
    "total_count": 3,
}
LISTED = [
    {
        "id": "profile-id-a",
        "name": "profile-name-a",
        "description": "profile-description-a",
        "glossaries": 2,
        "style_rules": 1,
        "translation_memories": 0,
    },
    {
        "id": "profile-id-b",
        "name": "profile-name-b",
        "description": "",
        "glossaries": 0,
        "style_rules": 0,
        "translation_memories": 0,
    },
]


class TestStyleProfileId(UnitTestCase):
    def test_style_profile_id__names_the_profile_of_the_site(self):
        # do it
        profile = Settings(records=mock.Mock(style_profile_id=" profile-a ")).style_profile_id

        # postcondition
        self.assertEqual(profile, "profile-a")

    def test_style_profile_id__names_none_without_one(self):
        # do it
        blank = Settings(records=mock.Mock(style_profile_id=" ")).style_profile_id
        no_record = Settings(records=mock.Mock(style_profile_id=None)).style_profile_id

        # postcondition
        self.assertEqual(blank, "")
        self.assertEqual(no_record, "")


class TestDeepLStyleProfile(UnitTestCase):
    def setUp(self):
        self.settings = mock.Mock()
        self.settings.glossary_id.return_value = "glossary-a"
        self.settings.translation_memory_id.return_value = "memory-a"
        self.settings.style_id.return_value = "style-a"
        self.settings.target_variant.return_value = None
        self.settings.api_url = ""
        self.settings.style_profile_id = "profile-a"
        self.settings.translation_context = ""
        patcher = mock.patch("interaktiv.translation.providers.deepl.settings", return_value=self.settings)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_translate__sends_the_profile_without_glossary_and_style_rules(self):
        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["style_profile_id"], "profile-a")
        self.assertNotIn("glossary_id", payload)
        self.assertNotIn("style_id", payload)
        self.assertNotIn("translation_memory_id", payload)

    def test_translate__sends_glossary_and_style_rules_without_a_profile(self):
        # setup
        self.settings.style_profile_id = ""

        # do it
        with mock.patch("requests.post", return_value=_response(payload=TRANSLATED)) as post:
            DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        payload = post.call_args.kwargs["json"]
        self.assertNotIn("style_profile_id", payload)
        self.assertEqual((payload["glossary_id"], payload["style_id"]), ("glossary-a", "style-a"))
        self.assertEqual(payload["translation_memory_id"], "memory-a")

    def test_translate__goes_on_plain_without_a_profile_deepl_refuses(self):
        # setup
        answers = [_response(status=404, payload={}), _response(payload=TRANSLATED)]

        # do it
        with mock.patch("requests.post", side_effect=answers) as post:
            result = DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(result, ["Text B"])
        retried = post.call_args_list[1].kwargs["json"]
        self.assertNotIn("style_profile_id", retried)
        self.assertNotIn("glossary_id", retried)
        self.assertNotIn("style_id", retried)

    def test_translate__fails_for_a_refused_key_profile_or_not(self):
        # do it
        with mock.patch("requests.post", return_value=_response(status=403, payload={})) as post:
            with self.assertRaises(TranslationError):
                DeepLProvider(api_key="abc").translate(["Text A"], "en", "de")

        # postcondition
        self.assertEqual(post.call_count, 1)

    def test_style_profiles__reads_the_profiles_of_the_account(self):
        # do it
        with mock.patch("requests.get", return_value=_response(payload=STYLE_PROFILES)) as get:
            profiles = DeepLProvider(api_key="abc").style_profiles()

        # postcondition
        self.assertEqual(profiles, LISTED)
        self.assertEqual(get.call_count, 1)
        self.assertTrue(get.call_args.args[0].startswith("https://api.deepl.com/v3/style_profiles?"))

    def test_style_profiles__reads_page_after_page(self):
        # setup
        full = {"style_profiles": [{"style_profile_id": f"profile-id-{n}"} for n in range(STYLE_PROFILES_PAGE_SIZE)]}
        last = {"style_profiles": [{"style_profile_id": "profile-id-last"}]}

        # do it
        with mock.patch("requests.get", side_effect=[_response(payload=full), _response(payload=last)]) as get:
            profiles = DeepLProvider(api_key="abc").style_profiles()

        # postcondition
        self.assertEqual(len(profiles), STYLE_PROFILES_PAGE_SIZE + 1)
        self.assertIn("page=1", get.call_args_list[1].args[0])


class TestStyleProfilesPost(TestCase):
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
        return self.api_session.post("/@translation-style-profiles", json=form)

    def test_post__is_for_site_managers_only(self):
        # setup
        self.api_session.auth = None

        # do it
        response = self._list()

        # postcondition
        self.assertEqual(response.status_code, 401)

    def test_post__lists_the_style_profiles_of_the_account(self):
        # do it
        with mock.patch("requests.get", return_value=_answer(**STYLE_PROFILES)):
            response = self._list()

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "provider": "DeepL", "style_profiles": LISTED})

    def test_post__tells_a_refused_key(self):
        # do it
        with mock.patch("requests.get", return_value=_answer(403)):
            response = self._list()

        # postcondition
        self.assertFalse(response.json()["ok"])
        self.assertEqual(response.json()["code"], "key_refused")

    def test_post__lists_none_for_a_provider_without_style_profiles(self):
        # do it
        response = self._list(provider="mock", api_key="")

        # postcondition
        self.assertEqual(response.json(), {"ok": True, "provider": MockProvider.title, "style_profiles": []})

    def test_patch__accepts_a_style_profile_id(self):
        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"style_profile_id": "profile-id-a"})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(_records().style_profile_id, "profile-id-a")

    def test_patch__accepts_an_emptied_style_profile_id(self):
        # setup
        _records().style_profile_id = "profile-id-a"
        transaction.commit()

        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"style_profile_id": None})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertFalse(_records().style_profile_id)

    def test_get__names_the_widget_of_the_style_profile(self):
        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        field = response.json()["schema"]["properties"]["style_profile_id"]
        self.assertEqual(field["widgetOptions"]["frontendOptions"]["widget"], "translation_style_profile")

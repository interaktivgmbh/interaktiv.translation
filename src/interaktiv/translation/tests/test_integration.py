import json
from unittest import mock

import plone.api as api
import transaction
from Acquisition import aq_base
from interaktiv.translation.controlpanels.api_key import API_KEY_PLACEHOLDER
from interaktiv.translation.helpers.encryption import is_encrypted
from interaktiv.translation.helpers.field_selection import ALWAYS_FIELDS, COPIED_FIELDS, EXCLUDED_FIELDS
from interaktiv.translation.testing import TestCase
from plone.app.testing import SITE_OWNER_NAME, SITE_OWNER_PASSWORD, TEST_USER_ID
from plone.protect.interfaces import IDisableCSRFProtection
from Products.statusmessages.interfaces import IStatusMessage
from plone.registry.interfaces import IRegistry
from zope.annotation.interfaces import IAnnotations
from plone.namedfile.file import NamedBlobFile, NamedBlobImage
from zope.component import getUtility
from zope.schema.interfaces import IVocabularyFactory
from plone.app.multilingual.interfaces import ITranslationManager
from zope.globalrequest import getRequest

from interaktiv.translation.translation_id import TRANSLATED_TITLE_KEY, TranslatedTitleIdChooser

from interaktiv.translation.registry.translation import ITranslationSettings
from interaktiv.translation.settings import Settings
from interaktiv.translation.storage import MACHINE_TRANSLATION_KEY, TranslationStorage
from interaktiv.translation.services.translate.post import TranslatePost
from interaktiv.translation.views.translate import TranslateContentView, TranslationAvailableView
from interaktiv.translation.testing import (
    INTERAKTIV_TRANSLATION_FUNCTIONAL_TESTING,
    INTERAKTIV_TRANSLATION_INTEGRATION_TESTING,
    INTERAKTIV_TRANSLATION_MULTILINGUAL_FUNCTIONAL_TESTING,
    INTERAKTIV_TRANSLATION_WORKING_COPY_FUNCTIONAL_TESTING,
    RelativeSession,
)


# the smallest valid GIF: one transparent pixel
GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff"
    b"!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)


def _records():
    return getUtility(IRegistry).forInterface(ITranslationSettings, check=False)


def _deepl(*texts):
    response = mock.Mock()
    response.status_code = 200
    response.ok = True
    response.json.return_value = {"translations": [{"text": t} for t in texts]}

    return response


class TestSettings(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def test_records__are_installed_and_empty_apart_from_the_defaults(self):
        # do it
        records = _records()

        # postcondition
        self.assertIsNone(records.api_key)
        self.assertIsNone(records.api_url)
        self.assertEqual(records.provider, "deepl")
        self.assertEqual(records.excluded_fields, list(EXCLUDED_FIELDS))
        self.assertEqual(records.always_fields, list(ALWAYS_FIELDS))
        self.assertEqual(records.copied_fields, list(COPIED_FIELDS))
        self.assertEqual(records.excluded_types, [])

    def test_provider__ships_deepl_and_the_mock(self):
        # do it
        vocabulary = self._providers()

        # postcondition
        self.assertEqual([term.value for term in vocabulary], ["deepl", "mock"])

    def _providers(self):
        from zope.schema.interfaces import IVocabularyFactory

        factory = getUtility(IVocabularyFactory, name="interaktiv.translation.Providers")

        return factory(self.portal)


class TestEditBarAction(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def _action(self):
        # not by traversal: an ObjectManager would acquire a missing name instead of answering None
        category = api.portal.get_tool("portal_actions")["object_buttons"]
        for action in category.objectValues():
            if action.getId() == "translate":
                return action

        return None

    def test_action__is_installed_where_both_front_ends_read_it(self):
        # do it
        action = self._action()

        # postcondition
        self.assertIsNotNone(action)
        self.assertEqual(action.title, "Translate")
        self.assertIn("@@translate-content", action.getProperty("url_expr"))

    def test_action__asks_the_view_whether_it_can_work_at_all(self):
        # do it
        condition = self._action().getProperty("available_expr")

        # postcondition
        self.assertIn("@@translation-available", condition)
        # a call, not an attribute read: restricted python may not read attributes off a view
        self.assertTrue(condition.endswith("()"))

    def test_action__needs_the_permission_to_manage_translations(self):
        # do it
        permissions = list(self._action().getProperty("permissions"))

        # postcondition
        self.assertEqual(permissions, ["plone.app.multilingual: Manage Translations"])


class TestTranslateService(TestCase):
    layer = INTERAKTIV_TRANSLATION_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.page = api.content.create(
            container=self.portal,
            type="Document",
            id="page",
            title="Guten Tag",
            description="Eine Seite",
        )
        _records().api_key = "test-key"
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        transaction.commit()

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def test_get__reports_what_the_site_can_translate_into(self):
        # do it
        response = self.api_session.get("/page/@translate")

        # postcondition
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["configured"])
        self.assertEqual(body["provider"], "deepl")
        self.assertEqual(body["languages"], [{"code": "en", "title": "en", "machine": True}])

    def test_get__offers_the_configured_target_languages_without_multilingual(self):
        # setup
        tool = api.portal.get_tool("portal_languages")
        tool.addSupportedLanguage("fr")
        tool.addSupportedLanguage("it")
        _records().target_languages = ["fr", "it"]
        transaction.commit()

        # do it
        response = self.api_session.get("/page/@translate")

        # postcondition
        languages = response.json()["languages"]
        self.assertEqual([entry["code"] for entry in languages], ["fr", "it"])
        self.assertTrue(all(entry["machine"] for entry in languages))

    def test_post__answers_the_translation_without_writing_it(self):
        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day")):
            response = self.api_session.post("/page/@translate", json={"target_language": "en", "text": "Guten Tag"})

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["text"], "Good day")

    def test_post__refuses_a_request_that_names_no_language(self):
        # do it
        response = self.api_session.post("/page/@translate", json={})

        # postcondition
        self.assertEqual(response.status_code, 400)

    def test_post__reports_an_unconfigured_site_as_503(self):
        # setup
        _records().api_key = None
        transaction.commit()

        # do it
        response = self.api_session.post("/page/@translate", json={"target_language": "en", "text": "Hallo"})

        # postcondition
        self.assertEqual(response.status_code, 503)
        self.assertIn("API key", response.json()["message"])
        self.assertEqual(response.json()["code"], "not_configured")

    def test_post__translates_the_content_fields_when_asked_for_the_page(self):
        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            response = self.api_session.post("/page/@translate", json={"target_language": "en"})

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["fields"],
            {"title": "Good day", "description": "A page"},
        )
        # nothing was written without save
        transaction.begin()
        self.assertEqual(self.page.title, "Guten Tag")

    def test_post__saves_in_place_on_a_site_that_has_no_second_language(self):
        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            response = self.api_session.post("/page/@translate", json={"target_language": "en", "save": True})

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["saved"])
        transaction.begin()
        self.assertEqual(self.page.title, "Good day")

    def test_post__stores_plain_text_without_html_entities(self):
        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "Here&#x27;s a page")):
            self.api_session.post("/page/@translate", json={"target_language": "en", "save": True})

        # postcondition
        transaction.begin()
        self.assertEqual(self.page.description, "Here's a page")

    def test_post__marks_the_page_it_wrote_in_place(self):
        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            self.api_session.post("/page/@translate", json={"target_language": "en", "save": True})

        # postcondition
        transaction.begin()
        marker = IAnnotations(self.page).get(MACHINE_TRANSLATION_KEY)
        self.assertEqual(marker["provider"], "DeepL")
        self.assertEqual(marker["target_language"], "en")

    def test_post__leaves_a_version_the_editor_can_go_back_to(self):
        # setup
        before = len(api.portal.get_tool("portal_repository").getHistory(self.page))

        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            self.api_session.post("/page/@translate", json={"target_language": "en", "save": True})

        # postcondition
        transaction.begin()
        history = api.portal.get_tool("portal_repository").getHistory(self.page)
        self.assertEqual(len(history), before + 1)
        self.assertEqual(history[0].comment, "Machine translation into en with DeepL")

    def test_post__records_the_language_the_page_now_holds(self):
        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            self.api_session.post("/page/@translate", json={"target_language": "en", "save": True})

        # postcondition
        transaction.begin()
        self.assertEqual(self.page.language, "en")

    def test_post__reports_what_it_did(self):
        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            response = self.api_session.post("/page/@translate", json={"target_language": "en", "save": True})

        # postcondition
        report = response.json()["report"]
        self.assertEqual(report["stored_as"], "in_place")
        self.assertFalse(report["created"])
        self.assertEqual(report["fields"], ["description", "title"])
        self.assertEqual(report["target_language"], "en")

    def test_post__reports_nothing_when_nothing_was_saved(self):
        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            response = self.api_session.post("/page/@translate", json={"target_language": "en"})

        # postcondition
        self.assertNotIn("report", response.json())

    def test_post__needs_the_permission_to_change_the_page(self):
        # setup
        self.api_session.auth = None

        # do it
        response = self.api_session.post("/page/@translate", json={"target_language": "en"})

        # postcondition
        self.assertEqual(response.status_code, 401)


class TestTranslateServiceOnAMultilingualSite(TestCase):
    layer = INTERAKTIV_TRANSLATION_MULTILINGUAL_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.portal.portal_workflow.setDefaultChain("simple_publication_workflow")
        # inside the German language root folder: a page outside one belongs to no language
        self.page = api.content.create(
            container=self.portal["de"],
            type="Document",
            id="page",
            title="Guten Tag",
            description="Eine Seite",
        )
        _records().api_key = "test-key"
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        transaction.commit()

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def _translate(self):
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            return self.api_session.post("/de/page/@translate", json={"target_language": "en", "save": True})

    def test_get__reports_status_per_language(self):
        # setup
        self._translate()
        transaction.begin()

        # do it
        response = self.api_session.get("/de/page/@translate")

        # postcondition
        translations = response.json()["translations"]
        self.assertEqual(translations["de"]["status"], "manual")
        self.assertEqual(translations["de"]["url"], self.page.absolute_url())
        self.assertEqual(translations["en"]["status"], "machine_unreviewed")
        self.assertIsNone(translations["en"]["working_copy"])

    def test_post__marks_the_sibling_as_machine_translated(self):
        # do it
        self._translate()

        # postcondition
        transaction.begin()
        marker = IAnnotations(self.portal["en"]["good-day"]).get(MACHINE_TRANSLATION_KEY)
        self.assertEqual(marker["provider"], "DeepL")
        self.assertEqual(marker["source_language"], "de")
        self.assertEqual(marker["target_language"], "en")
        self.assertIsNone(IAnnotations(self.page).get(MACHINE_TRANSLATION_KEY))

    def test_post__marks_the_source_language_it_was_given(self):
        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            self.api_session.post(
                "/de/page/@translate",
                json={"target_language": "en", "source_language": "fr", "save": True},
            )

        # postcondition
        transaction.begin()
        marker = IAnnotations(self.portal["en"]["good-day"]).get(MACHINE_TRANSLATION_KEY)
        self.assertEqual(marker["source_language"], "fr")

    def test_post__writes_into_the_language_sibling_instead_of_over_the_page(self):
        # do it
        response = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["saved"])
        transaction.begin()
        self.assertEqual(self.page.title, "Guten Tag")
        self.assertEqual(self.portal["en"]["good-day"].title, "Good day")

    def test_post__gives_the_sibling_the_order_its_blocks_are_shown_in(self):
        # setup
        api.content.create(
            container=self.portal["de"],
            type="Document",
            id="startseite",
            title="Startseite",
            blocks={"b1": {"@type": "slate", "plaintext": "Guten Tag"}},
            blocks_layout={"items": ["b1"]},
        )
        transaction.commit()

        # do it
        with mock.patch("requests.post", return_value=_deepl("Home", "Good day")):
            response = self.api_session.post("/de/startseite/@translate", json={"target_language": "en", "save": True})

        # postcondition
        self.assertEqual(response.status_code, 200)
        transaction.begin()
        sibling = self.portal["en"]["home"]
        self.assertEqual(sibling.blocks_layout, {"items": ["b1"]})
        self.assertEqual(set(sibling.blocks), {"b1"})
        self.assertEqual(sibling.blocks["b1"]["plaintext"], "Good day")

    def test_post__gives_each_of_the_two_pages_its_own_language(self):
        # do it
        self._translate()

        # postcondition
        transaction.begin()
        self.assertEqual(self.portal["en"]["good-day"].language, "en")
        self.assertEqual(self.page.language, "de")

    def test_post__reports_the_translation_it_created(self):
        # do it
        response = self._translate()

        # postcondition
        report = response.json()["report"]
        self.assertEqual(report["stored_as"], "translation")
        self.assertTrue(report["created"])
        self.assertEqual(report["title"], "Good day")

    def test_post__refuses_to_replace_an_existing_translation_unasked(self):
        # setup
        self._translate()
        transaction.begin()
        self.portal["en"]["good-day"].title = "Edited by hand"
        transaction.commit()

        # do it
        response = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "translation_exists")
        self.assertEqual(response.json()["values"], {"language": "en"})
        transaction.begin()
        self.assertEqual(self.portal["en"]["good-day"].title, "Edited by hand")

    def test_post__refuses_before_the_provider_is_paid(self):
        # setup
        self._translate()

        # do it
        response = self.api_session.post("/de/page/@translate", json={"target_language": "en", "save": True})

        # postcondition
        self.assertEqual(response.status_code, 409)

    def test_post__replaces_the_translation_when_asked_to(self):
        # setup
        self._translate()

        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            response = self.api_session.post(
                "/de/page/@translate", json={"target_language": "en", "save": True, "overwrite": True}
            )

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["saved"])
        transaction.begin()
        self.assertEqual(self.portal["en"]["good-day"].title, "Good day")

    def test_get__reports_which_languages_already_hold_a_translation(self):
        # setup
        self._translate()

        # do it
        response = self.api_session.get("/de/page/@translate")

        # postcondition
        translations = response.json()["translations"]
        self.assertIsNotNone(translations["en"]["url"])
        self.assertEqual(translations["de"]["url"], self.page.absolute_url())

    def test_get__reports_no_translations_where_none_exist(self):
        # do it
        response = self.api_session.get("/de/page/@translate")

        # postcondition
        translations = response.json()["translations"]
        self.assertEqual(translations["en"], {"url": None, "status": None, "working_copy": None})

    def test_get__does_not_offer_the_pages_own_language(self):
        # do it
        response = self.api_session.get("/de/page/@translate")

        # postcondition
        codes = [entry["code"] for entry in response.json()["languages"]]
        self.assertIn("en", codes)
        self.assertNotIn("de", codes)

    def test_get__offers_every_site_language_and_marks_the_machine_ones(self):
        # setup
        api.portal.get_tool("portal_languages").addSupportedLanguage("fr")
        _records().target_languages = ["en"]
        transaction.commit()

        # do it
        response = self.api_session.get("/de/page/@translate")

        # postcondition
        body = response.json()
        machine = {entry["code"]: entry["machine"] for entry in body["languages"]}
        self.assertEqual(machine, {"en": True, "fr": False})
        self.assertEqual(body["translations"]["fr"], {"url": None, "status": None, "working_copy": None})

    def test_get__drops_target_languages_the_site_does_not_have(self):
        # setup
        tool = api.portal.get_tool("portal_languages")
        tool.addSupportedLanguage("it")
        _records().target_languages = ["en", "it"]
        tool.removeSupportedLanguages(["it"])
        transaction.commit()

        # do it
        response = self.api_session.get("/de/page/@translate")

        # postcondition
        codes = [entry["code"] for entry in response.json()["languages"]]
        self.assertEqual(codes, ["en"])

    def test_vocabulary__drops_target_languages_the_site_does_not_have(self):
        # setup
        tool = api.portal.get_tool("portal_languages")
        tool.addSupportedLanguage("it")
        _records().target_languages = ["en", "it"]
        tool.removeSupportedLanguages(["it"])
        factory = getUtility(IVocabularyFactory, name="interaktiv.translation.TargetLanguages")

        # do it
        codes = [term.value for term in factory(self.page)]

        # postcondition
        self.assertEqual(codes, ["en"])

    def test_classic_view__shows_the_refusal_it_was_given(self):
        # setup
        self._translate()
        transaction.begin()
        request = self.portal.REQUEST
        request.form = {"target_language": "en"}
        view = TranslateContentView(self.portal["de"]["page"], request)
        view.template = mock.Mock(return_value="")

        # do it
        view.translate()

        # postcondition
        messages = IStatusMessage(request).show()
        self.assertIn("There is already a en translation", messages[-1].message)

    def test_translation_into_the_own_language__is_refused(self):
        # do it
        response = self.api_session.post(
            "/de/page/@translate", json={"target_language": "de", "save": True, "overwrite": True}
        )

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "own_language")
        self.assertEqual(response.json()["values"], {"language": "de"})
        transaction.begin()
        self.assertEqual(self.page.title, "Guten Tag")

    def test_post__maps_metadata_and_reports_it(self):
        # setup
        _records().metadata_mapping_table = {"subjects": [{"de": "Wert A", "en": "value a"}]}
        self.page.setSubject(("Wert A", "Wert X"))
        transaction.commit()

        # do it
        response = self._translate()

        # postcondition
        transaction.begin()
        translation = self.portal["en"]["good-day"]
        self.assertEqual(tuple(translation.Subject()), ("value a", "Wert X"))
        self.assertEqual(
            response.json()["report"]["metadata"],
            [
                {"field": "subjects", "before": "Wert A", "after": "value a"},
                {"field": "subjects", "before": "Wert X", "after": None},
            ],
        )

    def test_post__carries_the_chosen_fields_over_and_reports_them(self):
        # setup
        _records().metadata_selection = {"Document": {"subjects": "copy", "exclude_from_nav": "copy"}}
        self.page.setSubject(("Wert A", "Wert B"))
        self.page.exclude_from_nav = True
        transaction.commit()

        # do it
        response = self._translate()

        # postcondition
        transaction.begin()
        translation = self.portal["en"]["good-day"]
        self.assertEqual(tuple(translation.Subject()), ("Wert A", "Wert B"))
        self.assertTrue(translation.exclude_from_nav)
        self.assertCountEqual(response.json()["report"]["copied"], ["subjects", "exclude_from_nav"])

    def test_post__translates_a_list_of_texts_chosen_to_be_translated(self):
        # setup
        _records().metadata_selection = {"Document": {"subjects": "translate"}}
        self.page.setSubject(("Wert A", "Wert B"))
        transaction.commit()

        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page", "Value A", "Value B")) as post:
            self.api_session.post("/de/page/@translate", json={"target_language": "en", "save": True})

        # postcondition
        transaction.begin()
        translation = self.portal["en"]["good-day"]
        self.assertEqual(tuple(translation.Subject()), ("Value A", "Value B"))
        self.assertEqual(post.call_args.kwargs["json"]["text"][-2:], ["Wert A", "Wert B"])

    def test_post__carries_over_nothing_that_was_not_chosen(self):
        # setup
        self.page.setSubject(("Wert A",))
        transaction.commit()

        # do it
        response = self._translate()

        # postcondition
        transaction.begin()
        self.assertEqual(tuple(self.portal["en"]["good-day"].Subject()), ())
        self.assertEqual(response.json()["report"]["copied"], [])

    def test_post__translates_a_chosen_text_field(self):
        # setup
        _records().metadata_selection = {"Document": {"rights": "translate"}}
        self.page.rights = "Rechte"
        transaction.commit()

        # do it
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page", "Rights")):
            response = self.api_session.post("/de/page/@translate", json={"target_language": "en", "save": True})

        # postcondition
        self.assertEqual(response.status_code, 200)
        transaction.begin()
        self.assertEqual(self.portal["en"]["good-day"].rights, "Rights")

    def test_post__takes_a_text_field_over_where_the_site_chose_so(self):
        # setup
        _records().metadata_selection = {"Document": {"rights": "copy"}}
        self.page.rights = "Rechte"
        transaction.commit()

        # do it
        response = self._translate()

        # postcondition
        transaction.begin()
        self.assertEqual(self.portal["en"]["good-day"].rights, "Rechte")
        self.assertEqual(response.json()["report"]["copied"], ["rights"])

    def test_post__does_not_take_metadata_over_from_the_folder(self):
        # setup
        _records().metadata_selection = {"Document": {"field_a": "copy"}}
        _records().metadata_mapping_table = {"field_b": [{"de": "Wert B", "en": "value b"}]}
        self.portal["de"].field_a = "Wert A"
        self.portal["de"].field_b = "Wert B"
        transaction.commit()

        # do it
        response = self._translate()

        # postcondition
        transaction.begin()
        translation = aq_base(self.portal["en"]["good-day"])
        self.assertFalse(hasattr(translation, "field_a"))
        self.assertFalse(hasattr(translation, "field_b"))
        self.assertEqual(response.json()["report"]["copied"], [])
        self.assertEqual(response.json()["report"]["metadata"], [])


class TestTargetLanguageRefusal(TestCase):
    """Only a language offered for machine translation is translated into,
    whatever a request names: the front ends merely leave the others out."""

    layer = INTERAKTIV_TRANSLATION_MULTILINGUAL_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        # a site language, but not offered for machine translation
        api.portal.get_tool("portal_languages").addSupportedLanguage("fr")
        self.page = api.content.create(container=self.portal["de"], type="Document", id="page-a", title="Titel A")
        _records().api_key = "test-key"
        _records().target_languages = ["en"]
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        transaction.commit()

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def _translate(self, **body):
        with mock.patch("requests.post", return_value=_deepl("Title A")) as post:
            return self.api_session.post("/de/page-a/@translate", json=body), post

    def test_post__refuses_to_save_into_a_language_not_offered(self):
        # do it
        response, post = self._translate(target_language="fr", save=True, overwrite=True)

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "not_offered")
        self.assertEqual(response.json()["values"], {"language": "fr"})
        post.assert_not_called()
        transaction.begin()
        self.assertIsNone(TranslationStorage(self.page).existing_translation("fr"))

    def test_post__refuses_a_preview_as_well(self):
        # do it
        response, post = self._translate(target_language="fr")

        # postcondition
        self.assertEqual(response.status_code, 409)
        post.assert_not_called()

    def test_post__translates_into_an_offered_language(self):
        # do it
        response, post = self._translate(target_language="en")

        # postcondition
        self.assertEqual(response.status_code, 200)
        post.assert_called_once()

    def test_post__offers_every_site_language_for_an_emptied_setting(self):
        # setup
        _records().target_languages = []
        transaction.commit()

        # do it
        response, post = self._translate(target_language="fr")

        # postcondition
        self.assertEqual(response.status_code, 200)
        post.assert_called_once()

    def test_classic_view__refuses_a_language_not_offered(self):
        # setup
        transaction.begin()
        request = self.portal.REQUEST
        request.form = {"target_language": "fr"}
        view = TranslateContentView(self.portal["de"]["page-a"], request)
        view.template = mock.Mock(return_value="")

        # do it
        with mock.patch("requests.post", return_value=_deepl("Title A")) as post:
            view.translate()

        # postcondition
        post.assert_not_called()
        messages = IStatusMessage(request).show()
        self.assertIn("fr is not offered for machine translation", messages[-1].message)


class TestTranslatedShortNames(TestCase):
    """A new machine translation is named after its translated title, as one
    created by hand is; it does not keep the short name of the original."""

    layer = INTERAKTIV_TRANSLATION_MULTILINGUAL_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.page = api.content.create(container=self.portal["de"], type="Document", id="page-a", title="Titel A")
        _records().api_key = "test-key"
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        transaction.commit()

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def _translate(self):
        with mock.patch("requests.post", return_value=_deepl("Title A")):
            return self.api_session.post("/de/page-a/@translate", json={"target_language": "en", "save": True})

    def _translation(self):
        transaction.begin()
        return ITranslationManager(self.portal["de"]["page-a"]).get_translation("en")

    def test_post__names_the_translation_after_its_translated_title(self):
        # do it
        response = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._translation().getId(), "title-a")
        self.assertTrue(response.json()["@id"].endswith("/en/title-a"))
        self.assertNotIn("page-a", self.portal["en"].objectIds())

    def test_post__numbers_a_name_already_taken(self):
        # setup
        api.content.create(container=self.portal["en"], type="Document", id="title-a", title="Other A")
        transaction.commit()

        # do it
        self._translate()

        # postcondition
        self.assertEqual(self._translation().getId(), "title-a-1")

    def test_translation_made_otherwise__keeps_the_name_of_the_original(self):
        # do it
        transaction.begin()
        translation = ITranslationManager(self.portal["de"]["page-a"]).add_translation("en")

        # postcondition
        self.assertEqual(translation.getId(), "page-a")

    def _chosen_name(self, title, language):
        transaction.begin()
        IAnnotations(getRequest())[TRANSLATED_TITLE_KEY] = title

        return TranslatedTitleIdChooser(self.portal["de"]["page-a"])(self.portal["en"], language)

    def test_id_chooser__normalizes_by_the_rules_of_the_target_language(self):
        # do it
        german_name = self._chosen_name("Größe A", "de")
        english_name = self._chosen_name("Größe A", "en")

        # postcondition
        self.assertEqual(german_name, "groesse-a")
        self.assertEqual(english_name, "grosse-a")

    def test_id_chooser__names_a_japanese_title_as_plone_does(self):
        # do it
        name = self._chosen_name("タイトル A", "ja")

        # postcondition
        self.assertRegex(name, r"^[a-z0-9]{1,6}$")

    def test_id_chooser__falls_back_for_an_empty_title(self):
        # setup
        transaction.begin()
        IAnnotations(getRequest())[TRANSLATED_TITLE_KEY] = "  "

        # do it
        name = TranslatedTitleIdChooser(self.portal["de"]["page-a"])(self.portal["en"], "en")

        # postcondition
        self.assertEqual(name, "page-a")


class TestContentWithoutLanguage(TestCase):
    """Content without a language of its own is language independent, as
    plone.app.multilingual has it: not translated, by machine or by hand."""

    layer = INTERAKTIV_TRANSLATION_MULTILINGUAL_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        # outside the language root folders
        self.page = api.content.create(container=self.portal, type="Document", id="page-a", title="Titel A")
        self.page.language = ""
        _records().api_key = "test-key"
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        transaction.commit()

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def _translate(self, **body):
        payload = {"target_language": "en"}
        payload.update(body)
        with mock.patch("requests.post", return_value=_deepl("Title A")) as post:
            return self.api_session.post("/page-a/@translate", json=payload), post

    def test_post__refuses_to_save_before_the_provider_is_called(self):
        # setup
        before = set(self.portal.objectIds())

        # do it
        response, post = self._translate(save=True)

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "no_language")
        post.assert_not_called()
        transaction.begin()
        self.assertEqual(set(self.portal.objectIds()), before)

    def test_post__refuses_without_save_too(self):
        # do it
        response, post = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 409)
        post.assert_not_called()

    def test_get__reports_it_as_not_translatable_by_machine_or_by_hand(self):
        # do it
        body = self.api_session.get("/page-a/@translate").json()

        # postcondition
        self.assertFalse(body["translatable"])
        self.assertFalse(body["manual_translatable"])
        self.assertEqual(body["refusal"]["code"], "no_language")
        self.assertTrue(body["refusal"]["message"])

    def test_get__content_with_a_language_is_translatable(self):
        # setup
        api.content.create(container=self.portal["de"], type="Document", id="page-b", title="Titel B")
        transaction.commit()

        # do it
        body = self.api_session.get("/de/page-b/@translate").json()

        # postcondition
        self.assertTrue(body["translatable"])
        self.assertTrue(body["manual_translatable"])
        self.assertIsNone(body["refusal"])

    def test_available_view__hides_the_classic_action(self):
        # setup
        transaction.begin()

        # do it
        available = TranslationAvailableView(self.portal["page-a"], self.portal.REQUEST)()

        # postcondition
        self.assertFalse(available)


class TestContentOfAnUntranslatableType(TestCase):
    """A type without the behavior of plone.app.multilingual cannot be linked
    to a translation: refused before the provider is asked."""

    layer = INTERAKTIV_TRANSLATION_MULTILINGUAL_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        api.content.create(container=self.portal["de"], type="Document", id="page-a", title="Titel A")
        api.content.create(container=self.portal["de"], type="News Item", id="news-a", title="Titel A")
        fti = api.portal.get_tool("portal_types")["Document"]
        fti.behaviors = tuple(name for name in fti.behaviors if name != "plone.translatable")
        _records().api_key = "test-key"
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        transaction.commit()

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def _translate(self, **body):
        payload = {"target_language": "en"}
        payload.update(body)
        with mock.patch("requests.post", return_value=_deepl("Title A")) as post:
            return self.api_session.post("/de/page-a/@translate", json=payload), post

    def test_post__refuses_to_save_before_the_provider_is_called(self):
        # setup
        before = set(self.portal["en"].objectIds())

        # do it
        response, post = self._translate(save=True)

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "not_translatable")
        post.assert_not_called()
        transaction.begin()
        self.assertEqual(set(self.portal["en"].objectIds()), before)

    def test_post__refuses_without_save_too(self):
        # do it
        response, post = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "not_translatable")
        post.assert_not_called()

    def test_get__reports_it_as_not_translatable_by_machine_or_by_hand(self):
        # do it
        body = self.api_session.get("/de/page-a/@translate").json()

        # postcondition
        self.assertFalse(body["translatable"])
        self.assertFalse(body["manual_translatable"])
        self.assertEqual(body["refusal"]["code"], "not_translatable")
        self.assertTrue(body["refusal"]["message"])

    def test_get__content_of_a_translatable_type_is_translatable(self):
        # do it
        body = self.api_session.get("/de/news-a/@translate").json()

        # postcondition
        self.assertTrue(body["translatable"])
        self.assertTrue(body["manual_translatable"])

    def test_classic_action__is_not_offered(self):
        # do it
        result = self.portal["de"]["page-a"].restrictedTraverse("@@translation-available")()

        # postcondition
        self.assertFalse(result)


class TestWorkingCopyStorage(TestCase):
    """A multilingual site with plone.app.iterate installed: an existing
    translation is checked out, not overwritten."""

    layer = INTERAKTIV_TRANSLATION_WORKING_COPY_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.portal.portal_workflow.setDefaultChain("simple_publication_workflow")
        self.page = api.content.create(
            container=self.portal["de"],
            type="Document",
            id="page",
            title="Guten Tag",
            description="Eine Seite",
        )
        _records().api_key = "test-key"
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        transaction.commit()

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def _translate(self, **body):
        payload = {"target_language": "en", "save": True}
        payload.update(body)
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            return self.api_session.post("/de/page/@translate", json=payload)

    def _working_copy_of(self, translation):
        from plone.app.iterate.interfaces import ICheckinCheckoutPolicy

        return ICheckinCheckoutPolicy(translation).getWorkingCopy()

    def test_first_translation__is_created_without_a_working_copy(self):
        # do it
        response = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 200)
        transaction.begin()
        translation = self.portal["en"]["good-day"]
        self.assertEqual(translation.title, "Good day")
        self.assertIsNone(self._working_copy_of(translation))

    def test_second_translation__lands_in_a_working_copy_not_the_live_one(self):
        # setup
        self._translate()
        transaction.begin()
        self.portal["en"]["good-day"].title = "Edited by hand"
        transaction.commit()

        # do it
        response = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["saved"])
        transaction.begin()
        translation = self.portal["en"]["good-day"]
        self.assertEqual(translation.title, "Edited by hand")
        working_copy = self._working_copy_of(translation)
        self.assertIsNotNone(working_copy)
        self.assertEqual(working_copy.title, "Good day")

    def test_translation_into_the_own_language__checks_nothing_out(self):
        # do it
        response = self.api_session.post("/de/page/@translate", json={"target_language": "de", "save": True})

        # postcondition
        self.assertEqual(response.status_code, 409)
        transaction.begin()
        self.assertIsNone(self._working_copy_of(self.portal["de"]["page"]))

    def test_second_translation__is_refused_while_the_translation_is_locked(self):
        # setup
        from plone.locking.interfaces import ILockable

        self._translate()
        transaction.begin()
        ILockable(self.portal["en"]["good-day"]).lock()
        transaction.commit()

        # do it
        response = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "target_locked")
        self.assertEqual(response.json()["values"], {"language": "en"})
        transaction.begin()
        self.assertIsNone(self._working_copy_of(self.portal["en"]["good-day"]))

    def test_second_translation__names_a_missing_checkout_permission(self):
        # setup
        from AccessControl.Permission import Permission
        from plone.app.iterate.permissions import CheckoutPermission

        self._translate()
        transaction.begin()
        Permission(CheckoutPermission, (), self.portal["en"]["good-day"]).setRoles(())
        transaction.commit()

        # do it
        response = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "checkout_not_allowed")
        self.assertEqual(response.json()["values"], {"language": "en"})
        transaction.begin()
        self.assertIsNone(self._working_copy_of(self.portal["en"]["good-day"]))

    def test_second_translation__says_why_the_baseline_was_snapshotted(self):
        # setup
        self._translate()
        transaction.begin()
        self.portal["en"]["good-day"].title = "Edited by hand"
        transaction.commit()

        # do it
        self._translate()

        # postcondition
        transaction.begin()
        history = api.portal.get_tool("portal_repository").getHistory(self.portal["en"]["good-day"])
        self.assertEqual(history[0].comment, "Baseline before machine translation into en with DeepL")

    def _working_copy_path(self):
        transaction.begin()
        working_copy = self._working_copy_of(self.portal["en"]["good-day"])

        return "/" + "/".join(working_copy.getPhysicalPath()[2:])

    def test_post__on_a_working_copy_is_refused(self):
        # setup
        self._translate()
        self._translate()
        working_copy_path = self._working_copy_path()

        # do it
        preview = self.api_session.post(f"{working_copy_path}/@translate", json={"target_language": "de"})
        save = self.api_session.post(
            f"{working_copy_path}/@translate",
            json={"target_language": "de", "save": True, "overwrite": True},
        )
        # the storage guard stands behind the permission for copies made before the subscriber existed
        transaction.begin()
        working_copy = self._working_copy_of(self.portal["en"]["good-day"])
        refusal = TranslationStorage(working_copy).refusal("de", overwrite=True)

        # postcondition
        self.assertEqual(preview.status_code, 401)
        self.assertEqual(save.status_code, 401)
        self.assertIn("working copy", refusal)

    def test_get__points_a_working_copy_at_its_original(self):
        # setup
        self._translate()
        self._translate()
        working_copy_path = self._working_copy_path()

        # do it
        response = self.api_session.get(f"{working_copy_path}/@translate")

        # postcondition
        body = response.json()
        self.assertTrue(body["is_working_copy"])
        self.assertEqual(body["baseline_url"], self.portal["en"]["good-day"].absolute_url())

    def test_get__the_original_is_no_working_copy(self):
        # setup
        self._translate()
        transaction.begin()

        # do it
        response = self.api_session.get("/en/good-day/@translate")

        # postcondition
        body = response.json()
        self.assertFalse(body["is_working_copy"])
        self.assertIsNone(body["baseline_url"])

    def test_available_view__answers_false_on_a_working_copy(self):
        # setup
        self._translate()
        self._translate()
        transaction.begin()
        working_copy = self._working_copy_of(self.portal["en"]["good-day"])
        request = self.layer["request"]

        # do it
        on_working_copy = api.content.get_view("translation-available", working_copy, request)()
        on_original = api.content.get_view("translation-available", self.page, request)()

        # postcondition
        self.assertFalse(on_working_copy)
        self.assertTrue(on_original)

    def test_link_translations__on_a_working_copy_is_refused(self):
        # setup
        self._translate()
        self._translate()
        working_copy_path = self._working_copy_path()

        # do it
        response = self.api_session.post(
            f"{working_copy_path}/@translations",
            json={"id": self.page.absolute_url()},
        )

        # postcondition
        self.assertEqual(response.status_code, 401)

    def test_translation_locator__on_a_working_copy_is_refused(self):
        # setup
        self._translate()
        self._translate()
        working_copy_path = self._working_copy_path()

        # do it
        refused = self.api_session.get(f"{working_copy_path}/@translation-locator", params={"target_language": "de"})
        allowed = self.api_session.get("/en/good-day/@translation-locator", params={"target_language": "de"})

        # postcondition
        self.assertEqual(refused.status_code, 401)
        self.assertEqual(allowed.status_code, 200)

    def test_checkout__revokes_translation_management_on_the_copy(self):
        # setup
        from AccessControl import getSecurityManager

        from interaktiv.translation.subscribers.events import MANAGE_TRANSLATIONS_PERMISSION

        self._translate()
        self._translate()
        transaction.begin()
        translation = self.portal["en"]["good-day"]
        working_copy = self._working_copy_of(translation)

        # do it
        with api.env.adopt_user(SITE_OWNER_NAME):
            security = getSecurityManager()
            copy_manageable = security.checkPermission(MANAGE_TRANSLATIONS_PERMISSION, working_copy)
            original_manageable = security.checkPermission(MANAGE_TRANSLATIONS_PERMISSION, translation)

        # postcondition
        self.assertFalse(copy_manageable)
        self.assertTrue(original_manageable)

    def test_get__names_the_open_working_copy_per_language(self):
        # setup
        self._translate()
        self._translate()
        transaction.begin()

        # do it
        response = self.api_session.get("/de/page/@translate")

        # postcondition
        entry = response.json()["translations"]["en"]
        self.assertEqual(entry["status"], "machine_unreviewed")
        self.assertIsNotNone(entry["working_copy"])
        self.assertIn("copy_of_good-day", entry["working_copy"]["url"])
        self.assertEqual(entry["working_copy"]["status"], "machine_unreviewed")

    def test_third_translation__is_refused_while_a_working_copy_stands(self):
        # setup
        self._translate()
        self._translate()

        # do it
        response = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "target_working_copy")
        self.assertEqual(response.json()["values"], {"language": "en"})

    def test_overwrite__leaves_the_standing_working_copy_alone(self):
        # setup
        self._translate()
        self._translate()
        transaction.begin()
        working_copy = self._working_copy_of(self.portal["en"]["good-day"])
        title = working_copy.title

        # do it
        with mock.patch("requests.post", return_value=_deepl("Hello again", "A page")) as deepl:
            response = self.api_session.post(
                "/de/page/@translate",
                json={"target_language": "en", "save": True, "overwrite": True},
            )

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "target_working_copy")
        self.assertEqual(response.json()["values"], {"language": "en"})
        deepl.assert_not_called()
        transaction.begin()
        self.assertEqual(self._working_copy_of(self.portal["en"]["good-day"]).title, title)

    def test_post__reports_that_it_used_a_working_copy(self):
        # setup
        self._translate()

        # do it
        response = self._translate()

        # postcondition
        report = response.json()["report"]
        self.assertEqual(report["stored_as"], "working_copy")
        self.assertTrue(report["created"])

    def test_get__reports_the_working_copy_state(self):
        # setup
        self._translate()

        # do it
        without_copy = self.api_session.get("/de/page/@translate").json()
        # a second translation makes the working copy
        self._translate()
        with_copy = self.api_session.get("/de/page/@translate").json()

        # postcondition
        self.assertTrue(without_copy["working_copies_enabled"])
        self.assertIsNotNone(without_copy["translations"]["en"]["url"])
        self.assertIsNone(without_copy["translations"]["en"]["working_copy"])
        self.assertIsNotNone(with_copy["translations"]["en"]["working_copy"])

    def test_short_name__of_an_existing_translation_stays(self):
        # setup
        self._translate()
        transaction.begin()
        translation = ITranslationManager(self.portal["de"]["page"]).get_translation("en")
        name = translation.getId()

        # do it
        self._translate()

        # postcondition
        transaction.begin()
        self.assertEqual(name, "good-day")
        self.assertIn("good-day", self.portal["en"].objectIds())
        self.assertIsNotNone(self._working_copy_of(self.portal["en"]["good-day"]))

    def _translate_back(self, **body):
        # from the English translation back into German
        payload = {"target_language": "de"}
        payload.update(body)
        with mock.patch("requests.post", return_value=_deepl("Guten Tag", "Eine Seite")) as post:
            return self.api_session.post("/en/good-day/@translate", json=payload), post

    def test_source_with_an_open_working_copy__is_refused(self):
        # setup
        self._translate()
        self._translate()

        # do it
        response, post = self._translate_back(save=True)

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertIn("open working copy", response.json()["message"])
        self.assertEqual(response.json()["code"], "source_working_copy")
        post.assert_not_called()
        transaction.begin()
        self.assertIsNone(self._working_copy_of(self.portal["de"]["page"]))

    def test_source_with_an_open_working_copy__is_refused_without_save_too(self):
        # setup
        self._translate()
        self._translate()

        # do it
        response, post = self._translate_back()

        # postcondition
        self.assertEqual(response.status_code, 409)
        post.assert_not_called()

    def test_source__translates_again_once_its_working_copy_is_discarded(self):
        # setup
        from plone.app.iterate.interfaces import ICheckinCheckoutPolicy

        self._translate()
        self._translate()
        transaction.begin()
        working_copy = self._working_copy_of(self.portal["en"]["good-day"])
        ICheckinCheckoutPolicy(working_copy).cancelCheckout()
        transaction.commit()

        # do it
        response, post = self._translate_back()

        # postcondition
        self.assertEqual(response.status_code, 200)
        post.assert_called_once()

    def _check_out_again_after_deletions(self):
        # a working copy deleted as content leaves a broken relation, which iterate then finds first
        from plone.app.iterate.interfaces import ICheckinCheckoutPolicy

        self._translate()
        self._translate()
        transaction.begin()
        translation = self.portal["en"]["good-day"]
        for _deletion in range(2):
            api.content.delete(obj=self.portal["en"]["copy_of_good-day"], check_linkintegrity=False)
            ICheckinCheckoutPolicy(translation).checkout(self.portal["en"])
            transaction.commit()

    def test_source_with_an_open_working_copy__is_refused_despite_a_broken_relation(self):
        # setup
        self._check_out_again_after_deletions()

        # do it
        response, post = self._translate_back(save=True)

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "source_working_copy")
        post.assert_not_called()

    def test_get__names_the_open_working_copy_despite_a_broken_relation(self):
        # setup
        self._check_out_again_after_deletions()

        # do it
        body = self.api_session.get("/en/good-day/@translate").json()

        # postcondition
        self.assertIsNotNone(body["working_copy_url"])
        self.assertTrue(body["working_copy_url"].endswith("/en/copy_of_good-day"))

    def test_get__names_the_open_working_copy_of_the_content(self):
        # setup
        self._translate()
        self._translate()
        working_copy_path = self._working_copy_path()

        # do it
        source = self.api_session.get("/en/good-day/@translate").json()
        working_copy = self.api_session.get(f"{working_copy_path}/@translate").json()
        original = self.api_session.get("/de/page/@translate").json()

        # postcondition
        self.assertTrue(source["working_copy_url"].endswith(working_copy_path))
        self.assertIsNone(working_copy["working_copy_url"])
        self.assertIsNone(original["working_copy_url"])


class TestControlPanels(TestCase):
    layer = INTERAKTIV_TRANSLATION_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        transaction.commit()

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def test_patch__refuses_a_mapping_with_a_wrong_language(self):
        # do it
        response = self.api_session.patch(
            "/@controlpanels/translation",
            json={"metadata_mapping_table": {"field_a": [{"de": "Wert A", "Deutsch": "Wert B"}]}},
        )

        # postcondition
        self.assertEqual(response.status_code, 400)
        self.assertIn("no language code", response.text)
        transaction.begin()
        self.assertFalse(_records().metadata_mapping_table)

    def test_patch__refuses_a_mapping_of_the_wrong_shape(self):
        # do it
        response = self.api_session.patch(
            "/@controlpanels/translation",
            json={"metadata_mapping_table": {"field_a": {"de": "Wert A", "en": "value a"}}},
        )

        # postcondition
        self.assertEqual(response.status_code, 400)
        transaction.begin()
        self.assertFalse(_records().metadata_mapping_table)

    def test_patch__accepts_a_well_formed_mapping(self):
        # setup
        mapping = {"field_a": [{"de": "Wert A", "en": "value a"}, {"de": "Wert B"}]}

        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"metadata_mapping_table": mapping})
        read_back = self.api_session.get("/@controlpanels/translation")

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(_records().metadata_mapping_table, mapping)
        self.assertEqual(read_back.json()["data"]["metadata_mapping_table"], mapping)

    def test_patch__accepts_a_selection_of_fields_per_type(self):
        # setup
        selection = {"type_a": {"field_a": "translate", "field_b": "copy"}, "type_b": {}}

        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"metadata_selection": selection})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(_records().metadata_selection, selection)

    def test_patch__refuses_a_selection_of_the_wrong_shape(self):
        # a list of fields, as it was before a field named how it goes along, is refused too
        for selection in (
            {"type_a": "field_a"},
            {"type_a": ["field_a"]},
            {"type_a": {"field_a": "mapping"}},
            {"type_a": {"": "copy"}},
        ):
            with self.subTest(selection=selection):
                # do it
                response = self.api_session.patch("/@controlpanels/translation", json={"metadata_selection": selection})

                # postcondition
                self.assertEqual(response.status_code, 400)
                transaction.begin()
                self.assertFalse(_records().metadata_selection)

    def test_get__shows_a_type_the_site_no_longer_has(self):
        # setup
        records = getUtility(IRegistry).records
        records._values[f"{ITranslationSettings.__identifier__}.excluded_types"] = ["Image", "type_unknown"]
        transaction.commit()

        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        self.assertEqual(response.status_code, 200)
        tokens = [entry["token"] for entry in response.json()["data"]["excluded_types"]]
        self.assertEqual(tokens, ["Image", "type_unknown"])

    def test_get__shows_a_target_language_the_site_no_longer_has(self):
        # setup
        records = getUtility(IRegistry).records
        records._values[f"{ITranslationSettings.__identifier__}.target_languages"] = ["language_unknown"]
        transaction.commit()

        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        self.assertEqual(response.status_code, 200)
        tokens = [entry["token"] for entry in response.json()["data"]["target_languages"]]
        self.assertEqual(tokens, ["language_unknown"])

    def _offered_variants(self):
        from interaktiv.translation.vocabularies import translation as vocabularies

        provider = mock.Mock()
        provider.languages.return_value = [
            {"code": "EN-GB", "title": "English (British)"},
            {"code": "EN-US", "title": "English (American)"},
        ]
        vocabularies._variants_cache.clear()
        self.addCleanup(vocabularies._variants_cache.clear)

        return mock.patch.object(vocabularies.PROVIDERS, "get", return_value=mock.Mock(return_value=provider))

    def test_patch__accepts_a_language_variant_the_service_offers(self):
        # do it
        with self._offered_variants():
            response = self.api_session.patch("/@controlpanels/translation", json={"target_variants": ["EN-GB"]})
            read_back = self.api_session.get("/@controlpanels/translation")

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(_records().target_variants, ["EN-GB"])
        self.assertEqual(
            read_back.json()["data"]["target_variants"], [{"token": "EN-GB", "title": "English (British)"}]
        )

    def test_patch__refuses_two_variants_of_one_language(self):
        # do it
        with self._offered_variants():
            response = self.api_session.patch(
                "/@controlpanels/translation", json={"target_variants": ["EN-GB", "EN-US"]}
            )

        # postcondition
        self.assertEqual(response.status_code, 400)
        self.assertIn("Only one variant per language", response.text)
        transaction.begin()
        self.assertFalse(_records().target_variants)

    def test_patch__refuses_a_variant_the_service_does_not_offer(self):
        # do it
        with self._offered_variants():
            response = self.api_session.patch("/@controlpanels/translation", json={"target_variants": ["EN-AU"]})

        # postcondition
        self.assertEqual(response.status_code, 400)
        transaction.begin()
        self.assertFalse(_records().target_variants)

    def test_patch__accepts_a_type_the_site_has(self):
        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"excluded_types": ["Image"]})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(_records().excluded_types, ["Image"])

    def test_patch__accepts_glossary_ids_per_target_language(self):
        # do it
        response = self.api_session.patch(
            "/@controlpanels/translation", json={"glossary_ids": {"en": "glossary-a", "fr": "glossary-b"}}
        )

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(_records().glossary_ids, {"en": "glossary-a", "fr": "glossary-b"})

    def test_patch__refuses_glossary_ids_of_the_wrong_shape(self):
        for glossaries in ({"en": ""}, {"no language": "glossary-a"}, {"en": ["glossary-a"]}):
            with self.subTest(glossaries=glossaries):
                # do it
                response = self.api_session.patch("/@controlpanels/translation", json={"glossary_ids": glossaries})

                # postcondition
                self.assertEqual(response.status_code, 400)

    def test_configlet__is_installed_for_classic(self):
        # do it
        action_ids = [action.getId() for action in api.portal.get_tool("portal_controlpanel").listActions()]

        # postcondition
        self.assertIn("translation_controlpanel", action_ids)

    def test_volto_panel__serves_the_same_records(self):
        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertIn("api_key", response.json()["schema"]["properties"])
        self.assertIsNone(response.json()["data"]["api_key"])

    def test_volto_panel__never_hands_out_the_api_key(self):
        # setup
        _records().api_key = "key-value-a"
        transaction.commit()

        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        self.assertEqual(response.json()["data"]["api_key"], API_KEY_PLACEHOLDER)
        self.assertNotIn("key-value-a", response.text)

    def test_patch__keeps_the_api_key_for_the_placeholder(self):
        # setup
        _records().api_key = "key-value-a"
        transaction.commit()

        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"api_key": API_KEY_PLACEHOLDER})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(Settings().api_key, "key-value-a")
        self.assertTrue(is_encrypted(_records().api_key))

    def test_patch__takes_a_new_api_key(self):
        # setup
        _records().api_key = "key-value-a"
        transaction.commit()

        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"api_key": "key-value-b"})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(Settings().api_key, "key-value-b")
        self.assertTrue(is_encrypted(_records().api_key))

    def test_patch__removes_the_api_key_for_an_empty_value(self):
        # setup
        _records().api_key = "key-value-a"
        transaction.commit()

        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"api_key": ""})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertFalse(_records().api_key)

    def test_volto_panel__names_the_widget_of_the_choices_of_several(self):
        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        properties = response.json()["schema"]["properties"]
        for name in ("target_languages", "target_variants"):
            field = properties[name]
            self.assertEqual(field["widgetOptions"]["frontendOptions"]["widget"], "translation_choices")
            # what the standard widget of the front end needs is still told
            self.assertEqual(field["type"], "array")
            self.assertIn("vocabulary", field["items"])

    def test_volto_panel__names_the_widget_of_the_api_key(self):
        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        field = response.json()["schema"]["properties"]["api_key"]
        self.assertEqual(field["widgetOptions"]["frontendOptions"]["widget"], "translation_api_key")

    def test_mail_panel__keeps_its_own_password_field(self):
        # setup
        api.portal.set_registry_record("plone.smtp_pass", "password-a")
        transaction.commit()

        # do it
        response = self.api_session.get("/@controlpanels/mail")

        # postcondition
        self.assertEqual(response.json()["data"]["smtp_pass"], "password-a")

    def test_volto_panel__names_the_widget_of_the_metadata_mapping(self):
        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        field = response.json()["schema"]["properties"]["metadata_mapping_table"]
        self.assertEqual(field["widget"], "translation_metadata_mapping")
        self.assertEqual(field["type"], "dict")
        self.assertEqual(field["factory"], "JSONField")

    def test_volto_panel__offers_the_site_languages_as_target_languages(self):
        # do it
        response = self.api_session.get("/@controlpanels/translation")
        languages = self.api_session.get("/@vocabularies/interaktiv.translation.SiteLanguages")

        # postcondition
        field = response.json()["schema"]["properties"]["target_languages"]
        self.assertTrue(
            field["items"]["vocabulary"]["@id"].endswith("@vocabularies/interaktiv.translation.SiteLanguages")
        )
        self.assertEqual(languages.status_code, 200)
        self.assertTrue(languages.json()["items"])

    def test_volto_panel__offers_the_content_types_to_leave_out(self):
        # do it
        response = self.api_session.get("/@controlpanels/translation")
        types = self.api_session.get("/@vocabularies/interaktiv.translation.ContentTypes")

        # postcondition
        field = response.json()["schema"]["properties"]["excluded_types"]
        self.assertTrue(
            field["items"]["vocabulary"]["@id"].endswith("@vocabularies/interaktiv.translation.ContentTypes")
        )
        self.assertEqual(types.status_code, 200)
        self.assertIn("Document", [item["token"] for item in types.json()["items"]])

    def test_volto_panel__has_no_source_language_setting(self):
        # do it
        response = self.api_session.get("/@controlpanels/translation")

        # postcondition
        self.assertNotIn("default_source_language", response.json()["schema"]["properties"])

    def test_patch__refuses_a_target_language_the_site_does_not_have(self):
        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"target_languages": ["it"]})

        # postcondition
        self.assertEqual(response.status_code, 400)
        transaction.begin()
        self.assertEqual(_records().target_languages, [])

    def test_patch__accepts_a_site_language_as_target_language(self):
        # setup
        api.portal.get_tool("portal_languages").addSupportedLanguage("it")
        transaction.commit()

        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"target_languages": ["it"]})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(_records().target_languages, ["it"])

    def test_volto_panel__writes_the_key(self):
        # do it
        response = self.api_session.patch("/@controlpanels/translation", json={"api_key": "abc:fx"})

        # postcondition
        self.assertEqual(response.status_code, 204)
        transaction.begin()
        self.assertEqual(Settings().api_key, "abc:fx")
        self.assertTrue(is_encrypted(_records().api_key))

    def test_classic_form__is_reachable_for_a_manager(self):
        # do it
        view = self.get_view("translation-controlpanel", self.portal)

        # postcondition
        self.assertIsNotNone(view)


class TestSettingsSourceLanguage(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def test_default_source_language__is_the_site_default_language(self):
        # setup
        api.portal.set_registry_record("plone.default_language", "it")

        # do it
        language = Settings().default_source_language

        # postcondition
        self.assertEqual(language, "it")


class TestActionCondition(TestCase):
    layer = INTERAKTIV_TRANSLATION_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.page = api.content.create(container=self.portal, type="Document", id="page", title="Seite")

    def _evaluate(self):
        from Products.CMFCore.Expression import Expression, getExprContext

        category = api.portal.get_tool("portal_actions")["object_buttons"]
        action = [a for a in category.objectValues() if a.getId() == "translate"][0]
        expression = Expression(action.getProperty("available_expr"))

        return expression(getExprContext(self.portal, self.page))

    def test_condition__evaluates_where_it_actually_runs(self):
        # do it
        available = self._evaluate()

        # postcondition
        self.assertFalse(available)

    def test_condition__is_true_once_a_key_is_configured(self):
        # setup
        _records().api_key = "abc:fx"

        # do it
        available = self._evaluate()

        # postcondition
        self.assertTrue(available)


class TestCsrf(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def setUp(self) -> None:
        super().setUp()
        api.user.grant_roles(username=TEST_USER_ID, roles=["Manager"])
        self.page = api.content.create(
            container=self.portal, type="Document", id="page", title="Guten Tag", description="Eine Seite"
        )
        _records().api_key = "test-key"

    def _reply(self, body):
        request = self.layer["request"]
        request["BODY"] = json.dumps(body).encode("utf-8")
        # plone.rest builds its services as views and assigns the two attributes
        service = TranslatePost()
        service.context = self.page
        service.request = request
        with mock.patch("requests.post", return_value=_deepl("Good day", "A page")):
            service.reply()

        return request

    def test_reply__stands_down_csrf_for_the_request_that_writes(self):
        # do it
        request = self._reply({"target_language": "en", "save": True})

        # postcondition
        self.assertTrue(IDisableCSRFProtection.providedBy(request))

    def test_reply__leaves_csrf_alone_when_nothing_is_written(self):
        # do it
        request = self._reply({"target_language": "en"})

        # postcondition
        self.assertFalse(IDisableCSRFProtection.providedBy(request))


class TestExcludedTypes(TestCase):
    """A content type named in the control panel is never translated by
    machine."""

    layer = INTERAKTIV_TRANSLATION_MULTILINGUAL_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.image = api.content.create(container=self.portal["de"], type="Image", id="image", title="Bild")
        _records().api_key = "test-key"
        _records().excluded_types = ["Image"]
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        transaction.commit()

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def _translate(self, **body):
        payload = {"target_language": "en"}
        payload.update(body)
        with mock.patch("requests.post", return_value=_deepl("Picture")) as post:
            return self.api_session.post("/de/image/@translate", json=payload), post

    def test_post__refuses_an_image_before_the_provider_is_called(self):
        # do it
        response, post = self._translate(save=True)

        # postcondition
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "excluded_type")
        post.assert_not_called()
        transaction.begin()
        self.assertNotIn("image", self.portal["en"].objectIds())

    def test_post__refuses_a_preview_as_well(self):
        # do it
        response, post = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 409)
        post.assert_not_called()

    def test_get__reports_the_type_as_not_translatable(self):
        # do it
        response = self.api_session.get("/de/image/@translate")

        # postcondition
        self.assertFalse(response.json()["translatable"])
        self.assertEqual(response.json()["refusal"]["code"], "excluded_type")
        # by hand, as Plone's own form does it, it still is
        self.assertTrue(response.json()["manual_translatable"])

    def test_available_view__hides_the_action_for_an_image(self):
        # setup
        transaction.begin()
        view = TranslationAvailableView(self.portal["de"]["image"], self.portal.REQUEST)

        # do it
        available = view()

        # postcondition
        self.assertFalse(available)

    def test_an_emptied_setting__lets_images_be_translated(self):
        # setup
        _records().excluded_types = []
        transaction.commit()

        # do it
        response, post = self._translate()

        # postcondition
        self.assertEqual(response.status_code, 200)
        post.assert_called_once()


class TestImagesAndFiles(TestCase):
    """An image or a file is translated like a page; its file, the type's
    main field, always comes along as a copy of its own."""

    layer = INTERAKTIV_TRANSLATION_MULTILINGUAL_FUNCTIONAL_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.image = api.content.create(
            container=self.portal["de"],
            type="Image",
            id="image",
            title="Bild",
            image=NamedBlobImage(data=GIF, contentType="image/gif", filename="bild.gif"),
        )
        self.file = api.content.create(
            container=self.portal["de"],
            type="File",
            id="file",
            title="Datei",
            file=NamedBlobFile(data=b"Inhalt", contentType="text/plain", filename="datei.txt"),
        )
        _records().api_key = "test-key"
        self.api_session = RelativeSession(self.portal.absolute_url(), test=self)
        self.api_session.headers.update({"Accept": "application/json"})
        self.api_session.auth = (SITE_OWNER_NAME, SITE_OWNER_PASSWORD)
        transaction.commit()

    def tearDown(self) -> None:
        self.api_session.close()
        super().tearDown()

    def _translate(self, path, answer):
        with mock.patch("requests.post", return_value=_deepl(answer)):
            return self.api_session.post(f"{path}/@translate", json={"target_language": "en", "save": True})

    def test_post__translates_an_image_and_copies_its_file(self):
        # do it
        response = self._translate("/de/image", "Picture")

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["report"]["copied"], ["image"])
        transaction.begin()
        translation = self.portal["en"]["picture"]
        self.assertEqual(translation.title, "Picture")
        self.assertEqual(translation.image.data, GIF)
        self.assertEqual(translation.image.filename, "bild.gif")
        self.assertIsNot(aq_base(translation.image), aq_base(self.portal["de"]["image"].image))

    def test_post__translates_a_file_and_copies_its_file(self):
        # do it
        response = self._translate("/de/file", "File")

        # postcondition
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["report"]["copied"], ["file"])
        transaction.begin()
        translation = self.portal["en"]["file"]
        self.assertEqual(translation.title, "File")
        self.assertEqual(translation.file.data, b"Inhalt")
        self.assertEqual(translation.file.contentType, "text/plain")
        self.assertIsNot(aq_base(translation.file), aq_base(self.portal["de"]["file"].file))

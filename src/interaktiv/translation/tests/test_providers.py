from unittest import TestCase, mock

from interaktiv.translation.providers.base import (
    PROVIDERS,
    ProviderRegistry,
    TranslationError,
    TranslationProvider,
)
from interaktiv.translation.providers.mock import MockProvider
from interaktiv.translation.providers.deepl import (
    FREE_API,
    MAX_REQUEST_BYTES,
    MAX_TEXTS_PER_REQUEST,
    PRO_API,
    RETRY_ATTEMPTS,
    DeepLProvider,
)


class Fake(TranslationProvider):
    name = "fake"
    title = "Fake"

    def translate(self, texts, target_language, source_language=None):
        return [f"{text}!" for text in texts]

    def languages(self):
        return []

    def configured(self):
        return True


class TestProviderRegistry(TestCase):
    def test_register__serves_the_provider_under_its_name(self):
        # setup
        registry = ProviderRegistry()

        # do it
        registry.register(Fake)

        # postcondition
        self.assertIs(registry.get("fake"), Fake)
        self.assertEqual(registry.names(), ["fake"])

    def test_register__refuses_a_provider_without_a_name(self):
        # setup
        class Nameless(Fake):
            name = ""

        # do it
        with self.assertRaises(ValueError):
            ProviderRegistry().register(Nameless)

    def test_get__answers_nothing_for_an_unknown_provider(self):
        # do it
        provider = ProviderRegistry().get("nope")

        # postcondition
        self.assertIsNone(provider)

    def test_titles__pairs_every_name_with_something_readable(self):
        # setup
        registry = ProviderRegistry()
        registry.register(Fake)

        # do it
        titles = registry.titles()

        # postcondition
        self.assertEqual(titles, [{"name": "fake", "title": "Fake"}])


def _response(status=200, payload=None, text=""):
    response = mock.Mock()
    response.status_code = status
    response.ok = 200 <= status < 300
    response.json.return_value = payload or {}
    response.text = text

    return response


class TestDeepLProvider(TestCase):
    def test_api_url__free_key_goes_to_the_free_host(self):
        # do it
        api_url = DeepLProvider(api_key="abc:fx").api_url

        # postcondition
        self.assertEqual(api_url, FREE_API)

    def test_api_url__any_other_key_goes_to_the_pro_host(self):
        # do it
        api_url = DeepLProvider(api_key="abc").api_url

        # postcondition
        self.assertEqual(api_url, PRO_API)

    def test_api_url__an_explicit_url_wins(self):
        # setup
        provider = DeepLProvider(api_key="abc:fx", api_url="http://proxy.test/v2/")

        # do it
        api_url = provider.api_url

        # postcondition
        self.assertEqual(api_url, "http://proxy.test/v2")

    def test_configured__is_the_key_and_nothing_else(self):
        # do it
        configured_without_key = DeepLProvider(api_key="").configured()
        configured_with_key = DeepLProvider(api_key="abc").configured()

        # postcondition
        self.assertFalse(configured_without_key)
        self.assertTrue(configured_with_key)

    def test_translate__refuses_before_asking_when_unconfigured(self):
        # setup
        provider = DeepLProvider(api_key="")

        # do it
        with mock.patch("requests.post") as post:
            with self.assertRaises(TranslationError) as caught:
                provider.translate(["Hallo"], "EN")

        # postcondition
        self.assertEqual(caught.exception.status, 503)
        post.assert_not_called()

    def test_translate__sends_the_variant_the_site_chose_for_the_language(self):
        # setup
        chosen = mock.Mock()
        chosen.target_variant.side_effect = lambda language: "EN-GB" if language.startswith("en") else None
        chosen.glossary_id.return_value = None
        chosen.translation_memory_id.return_value = None
        chosen.style_id.return_value = None
        chosen.style_profile_id = ""
        chosen.translation_context = ""
        provider = DeepLProvider(api_key="abc:fx")

        # do it
        with mock.patch("interaktiv.translation.providers.deepl.settings", return_value=chosen):
            with mock.patch(
                "requests.post",
                return_value=_response(payload={"translations": [{"text": "Text A"}]}),
            ) as post:
                provider.translate(["Text A"], "en", "de")
                provider.translate(["Text A"], "en-au", "de")
                provider.translate(["Text A"], "fr", "de")

        # postcondition
        targets = [call.kwargs["json"]["target_lang"] for call in post.call_args_list]
        self.assertEqual(targets, ["EN-GB", "EN-GB", "FR"])

    def test_translate__sends_html_handling_and_the_normalised_language(self):
        # setup
        provider = DeepLProvider(api_key="abc:fx")

        # do it
        with mock.patch(
            "requests.post",
            return_value=_response(payload={"translations": [{"text": "Hello"}]}),
        ) as post:
            result = provider.translate(["Hallo"], "en-gb", "de")

        # postcondition
        self.assertEqual(result, ["Hello"])
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["target_lang"], "EN-GB")
        self.assertEqual(payload["source_lang"], "DE")
        self.assertEqual(payload["tag_handling"], "html")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "DeepL-Auth-Key abc:fx")

    def test_translate__leaves_the_source_out_when_it_only_repeats_the_target(self):
        # setup
        provider = DeepLProvider(api_key="abc")

        # do it
        with mock.patch(
            "requests.post",
            return_value=_response(payload={"translations": [{"text": "Hello"}]}),
        ) as post:
            provider.translate(["Hallo"], "en-gb", "en")

        # postcondition
        self.assertNotIn("source_lang", post.call_args.kwargs["json"])

    def test_translate__keeps_empty_texts_in_place_without_sending_them(self):
        # setup
        provider = DeepLProvider(api_key="abc")

        # do it
        with mock.patch(
            "requests.post",
            return_value=_response(payload={"translations": [{"text": "Hello"}]}),
        ) as post:
            result = provider.translate(["", "Hallo", "   "], "EN")

        # postcondition
        self.assertEqual(result, ["", "Hello", "   "])
        self.assertEqual(post.call_args.kwargs["json"]["text"], ["Hallo"])

    def test_translate__does_not_call_at_all_when_there_is_nothing_to_say(self):
        # do it
        with mock.patch("requests.post") as post:
            result = DeepLProvider(api_key="abc").translate(["", " "], "EN")

        # postcondition
        self.assertEqual(result, ["", " "])
        post.assert_not_called()

    def test_translate__refuses_a_single_text_over_the_budget(self):
        # setup
        provider = DeepLProvider(api_key="abc")

        # do it
        with mock.patch("requests.post") as post:
            with self.assertRaises(TranslationError) as caught:
                provider.translate(["x" * (MAX_REQUEST_BYTES + 1)], "EN")

        # postcondition
        self.assertEqual(caught.exception.status, 413)
        post.assert_not_called()

    def test_translate__splits_more_texts_than_deepl_takes_into_two_requests(self):
        # setup
        provider = DeepLProvider(api_key="abc")
        texts = [f"text {index}" for index in range(MAX_TEXTS_PER_REQUEST + 1)]
        first = _response(
            payload={"translations": [{"text": f"TEXT {index}"} for index in range(MAX_TEXTS_PER_REQUEST)]}
        )
        second = _response(payload={"translations": [{"text": f"TEXT {MAX_TEXTS_PER_REQUEST}"}]})

        # do it
        with mock.patch("requests.post", side_effect=[first, second]) as post:
            result = provider.translate(texts, "EN")

        # postcondition
        self.assertEqual(post.call_count, 2)
        self.assertEqual(len(post.call_args_list[0].kwargs["json"]["text"]), MAX_TEXTS_PER_REQUEST)
        self.assertEqual(post.call_args_list[1].kwargs["json"]["text"], [f"text {MAX_TEXTS_PER_REQUEST}"])
        self.assertEqual(result[0], "TEXT 0")
        self.assertEqual(result[-1], f"TEXT {MAX_TEXTS_PER_REQUEST}")

    def test_translate__cuts_a_new_request_when_the_byte_budget_is_full(self):
        # setup
        provider = DeepLProvider(api_key="abc")
        first = _response(payload={"translations": [{"text": "TEXT A"}, {"text": "TEXT B"}]})
        second = _response(payload={"translations": [{"text": "TEXT C"}]})

        # do it
        with mock.patch("interaktiv.translation.providers.deepl.MAX_REQUEST_BYTES", 12):
            with mock.patch("requests.post", side_effect=[first, second]) as post:
                result = provider.translate(["text a", "text b", "text c"], "EN")

        # postcondition
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args_list[0].kwargs["json"]["text"], ["text a", "text b"])
        self.assertEqual(result, ["TEXT A", "TEXT B", "TEXT C"])

    def test_translate_texts_by_key__bundles_all_fields_into_one_request(self):
        # setup
        provider = DeepLProvider(api_key="abc")
        answers = {"translations": [{"text": "TITLE"}, {"text": "TEXT A"}, {"text": "TEXT B"}]}

        # do it
        with mock.patch("requests.post", return_value=_response(payload=answers)) as post:
            result = provider.translate_texts_by_key({"field_a": ["title"], "field_b": ["text a", "text b"]}, "EN")

        # postcondition
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["json"]["text"], ["title", "text a", "text b"])
        self.assertEqual(result, {"field_a": ["TITLE"], "field_b": ["TEXT A", "TEXT B"]})

    def test_translate__names_a_refused_key_rather_than_a_generic_failure(self):
        # do it
        with mock.patch("requests.post", return_value=_response(status=403)):
            with self.assertRaises(TranslationError) as caught:
                DeepLProvider(api_key="abc").translate(["Hallo"], "EN")

        # postcondition
        self.assertEqual(caught.exception.status, 403)
        self.assertIn("refused the API key", str(caught.exception))

    def test_translate__reports_a_used_up_quota_as_a_rate_limit(self):
        # do it
        with mock.patch("requests.post", return_value=_response(status=456)):
            with self.assertRaises(TranslationError) as caught:
                DeepLProvider(api_key="abc").translate(["Hallo"], "EN")

        # postcondition
        self.assertEqual(caught.exception.status, 429)
        self.assertIn("quota", str(caught.exception))

    def test_translate__retries_a_rate_limited_request(self):
        # setup
        provider = DeepLProvider(api_key="abc")
        answers = [
            _response(status=429),
            _response(payload={"translations": [{"text": "Hello"}]}),
        ]

        # do it
        with mock.patch("interaktiv.translation.providers.deepl.time.sleep") as sleep:
            with mock.patch("requests.post", side_effect=answers) as post:
                result = provider.translate(["Hallo"], "EN")

        # postcondition
        self.assertEqual(result, ["Hello"])
        self.assertEqual(post.call_count, 2)
        self.assertEqual(sleep.call_count, 1)

    def test_translate__gives_up_when_the_rate_limit_stays(self):
        # setup
        provider = DeepLProvider(api_key="abc")

        # do it
        with mock.patch("interaktiv.translation.providers.deepl.time.sleep") as sleep:
            with mock.patch("requests.post", return_value=_response(status=429)) as post:
                with self.assertRaises(TranslationError) as caught:
                    provider.translate(["Hallo"], "EN")

        # postcondition
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual(post.call_count, RETRY_ATTEMPTS)
        self.assertEqual(sleep.call_count, RETRY_ATTEMPTS - 1)

    def test_translate__reports_an_unreachable_deepl_as_such(self):
        # setup
        import requests

        # do it
        with mock.patch("requests.post", side_effect=requests.ConnectionError("no route")):
            with self.assertRaises(TranslationError) as caught:
                DeepLProvider(api_key="abc").translate(["Hallo"], "EN")

        # postcondition
        self.assertIn("not reachable", str(caught.exception))

    def test_translate__refuses_an_answer_that_lost_a_text(self):
        # do it
        with mock.patch("requests.post", return_value=_response(payload={"translations": []})):
            with self.assertRaises(TranslationError):
                DeepLProvider(api_key="abc").translate(["Hallo"], "EN")

    def test_languages__is_empty_rather_than_broken_when_deepl_is_down(self):
        # setup
        import requests

        # do it
        with mock.patch("requests.get", side_effect=requests.ConnectionError("no route")):
            languages = DeepLProvider(api_key="abc").languages()

        # postcondition
        self.assertEqual(languages, [])

    def test_languages__asks_only_when_there_is_a_key(self):
        # do it
        with mock.patch("requests.get") as get:
            languages = DeepLProvider(api_key="").languages()

        # postcondition
        self.assertEqual(languages, [])
        get.assert_not_called()

    def test_languages__reads_the_codes_and_names_deepl_offers(self):
        # do it
        with mock.patch(
            "requests.get",
            return_value=_response(payload=[{"language": "EN-GB", "name": "English (British)"}]),
        ) as get:
            languages = DeepLProvider(api_key="abc").languages()

        # postcondition
        self.assertEqual(languages, [{"code": "EN-GB", "title": "English (British)"}])
        self.assertTrue(get.call_args.args[0].endswith("/languages?type=target"))


class TestMockProvider(TestCase):
    def setUp(self):
        super().setUp()

        self.provider = MockProvider()

    def test_registered__is_in_the_stock_registry(self):
        # do it
        provider = PROVIDERS.get("mock")

        # postcondition
        self.assertIs(provider, MockProvider)

    def test_configured__needs_no_key(self):
        # do it
        configured = self.provider.configured()

        # postcondition
        self.assertTrue(configured)

    def test_languages__offers_the_codes_without_asking_anyone(self):
        # do it
        languages = self.provider.languages()

        # postcondition
        self.assertEqual(languages, [{"code": "DE", "title": "Deutsch"}, {"code": "EN", "title": "English"}])

    def test_translate__uppercases_each_text(self):
        # do it
        result = self.provider.translate(["some text", "other text"], "EN")

        # postcondition
        self.assertEqual(result, ["SOME TEXT", "OTHER TEXT"])

    def test_translate__leaves_tags_and_entities_untouched(self):
        # setup
        html = '<p>some <strong>text</strong> &amp; <a href="https://interaktiv.de">link</a></p>'

        # do it
        result = self.provider.translate([html], "EN")

        # postcondition
        self.assertEqual(
            result,
            ['<p>SOME <strong>TEXT</strong> &amp; <a href="https://interaktiv.de">LINK</a></p>'],
        )

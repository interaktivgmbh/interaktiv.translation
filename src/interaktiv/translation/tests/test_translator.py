from unittest import TestCase, mock

from zope import schema

from Acquisition import Implicit

from plone.namedfile.file import NamedFile, NamedImage

from interaktiv.translation.extractors import ExtractorRegistry, FieldExtractor, TextExtractor
from interaktiv.translation.providers.base import TranslationProvider
from interaktiv.translation.translator import ContentTranslator

# the smallest valid GIF: one transparent pixel
GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff"
    b"!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)


class Upper(TranslationProvider):
    name = "upper"
    title = "Upper"

    def __init__(self):
        self.calls = []

    def translate(self, texts, target_language, source_language=None):
        self.calls.append((list(texts), target_language, source_language))

        return [text.upper() for text in texts]

    def languages(self):
        return []

    def configured(self):
        return True


class Content:
    def __init__(self, **fields):
        for name, value in fields.items():
            setattr(self, name, value)


class Folder(Implicit):
    def __init__(self, **fields):
        for name, value in fields.items():
            setattr(self, name, value)


class AcquiringContent(Folder):
    """Content that acquires what it lacks from the folder it is in."""


class TestContentTranslator(TestCase):
    def setUp(self):
        self.provider = Upper()
        self.settings = mock.Mock(
            block_text_keys=None,
            default_source_language="de",
            link_fields=[],
        )
        self.settings.get_metadata_mapping.return_value = {}
        # storage: the fallback to the default language
        for module in ("translator", "storage"):
            patcher = mock.patch(
                f"interaktiv.translation.{module}.settings",
                return_value=self.settings,
            )
            patcher.start()
            self.addCleanup(patcher.stop)
        # which fields go along and how, here decided by the test
        self.modes = {"title": "translate", "description": "translate", "blocks": "translate"}
        patcher = mock.patch(
            "interaktiv.translation.translator.get_handled_fields",
            side_effect=lambda *args: dict(self.modes),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _translator(self):
        return ContentTranslator(translation_provider=self.provider)

    def test_fields_of__names_only_the_fields_the_content_has(self):
        # setup
        content = Content(title="Titel", blocks={})

        # do it
        fields = self._translator().fields_of(content)

        # postcondition
        self.assertEqual(fields, ["title", "blocks"])

    def test_translate__answers_the_translated_fields_without_writing_them(self):
        # setup
        content = Content(title="Titel", description="Beschreibung")

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result, {"title": "TITEL", "description": "BESCHREIBUNG"})
        self.assertEqual(content.title, "Titel")

    def test_translate__passes_the_configured_source_language(self):
        # setup
        content = Content(title="Titel")

        # do it
        self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(self.provider.calls[0][2], "de")

    def test_translate__never_takes_the_language_of_a_folder_above(self):
        # setup
        folder = Folder(language="fr")
        content = AcquiringContent(title="Titel").__of__(folder)

        # do it
        self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(self.provider.calls[0][2], "de")

    def test_translate__lets_the_caller_override_the_source_language(self):
        # do it
        self._translator().translate(Content(title="Title"), "DE", source_language="en")

        # postcondition
        self.assertEqual(self.provider.calls[0][2], "en")

    def test_translate__skips_a_field_that_is_empty(self):
        # setup
        content = Content(title="Titel", description="", blocks={})

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(list(result), ["title"])

    def test_translate__keeps_going_when_one_field_cannot_be_read(self):
        # setup
        class Exploding(FieldExtractor):
            def handles(self, value):
                return value == "boom"

            def texts(self, value):
                raise RuntimeError("this field is broken")

            def rebuild(self, value, translated):
                return value

        registry = ExtractorRegistry([TextExtractor()])
        registry.register(Exploding())
        translator = ContentTranslator(translation_provider=self.provider, extractors=registry)

        # do it
        result = translator.translate(Content(title="boom", description="Text"), "EN")

        # postcondition
        self.assertEqual(result, {"description": "TEXT"})

    def test_translate__carries_the_block_order_along_with_the_blocks(self):
        # setup
        content = Content(
            title="Titel",
            blocks={"b1": {"title": "Hallo"}},
            blocks_layout={"items": ["b1"]},
        )

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result["blocks_layout"], {"items": ["b1"]})
        self.assertEqual(result["blocks"], {"b1": {"title": "HALLO"}})

    def test_translate__reads_another_json_field_like_the_blocks(self):
        # setup
        self.modes.update({"field_a": "translate"})
        content = Content(field_a={"items": [{"title": "Titel A", "icon": "icon-a"}]})

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result, {"field_a": {"items": [{"title": "TITEL A", "icon": "icon-a"}]}})

    def test_translate__reads_a_json_field_with_a_list_on_top(self):
        # setup
        self.modes.update({"field_a": "translate"})
        content = Content(field_a=[{"title": "Titel A", "icon": "icon-a"}, {"title": "Titel B"}])

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result, {"field_a": [{"title": "TITEL A", "icon": "icon-a"}, {"title": "TITEL B"}]})

    def test_translate__another_json_field_does_not_carry_the_block_order(self):
        # setup
        self.modes = {"field_a": "translate"}
        content = Content(field_a={"items": [{"title": "Titel A"}]}, blocks_layout={"items": ["block-a"]})

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result, {"field_a": {"items": [{"title": "TITEL A"}]}})

    def test_translate__takes_a_json_field_over_unchanged(self):
        # setup
        self.modes.update({"field_a": "copy"})
        value = {"items": [{"title": "Titel A", "href": [{"@id": "/de/page-a"}]}]}
        content = Content(field_a=value)

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result, {"field_a": value})
        self.assertIsNot(result["field_a"], value)
        self.assertEqual(self.provider.calls, [])

    def _with_schema(self, **fields):
        patcher = mock.patch(
            "interaktiv.translation.translator.schema_field",
            side_effect=lambda content, name: fields.get(name),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_translate__translates_every_value_of_a_list_of_texts(self):
        # setup
        self.modes = {"field_a": "translate"}
        self._with_schema(field_a=schema.Tuple(value_type=schema.TextLine()))
        content = Content(field_a=("Wort A", "Wort B"))

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result, {"field_a": ("WORT A", "WORT B")})
        self.assertEqual(self.provider.calls[0][0], ["Wort A", "Wort B"])

    def test_translate__drops_values_of_a_list_that_share_a_translation(self):
        # setup
        self.modes = {"field_a": "translate"}
        self._with_schema(field_a=schema.List(value_type=schema.TextLine()))
        content = Content(field_a=["Wort A", "wort a", "Wort B"])

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result, {"field_a": ["WORT A", "WORT B"]})

    def test_translate__leaves_a_list_of_strings_alone_where_the_field_lists_no_texts(self):
        # setup
        self.modes = {"field_a": "translate"}
        content = Content(field_a=["token-a", "token-b"])

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result, {"field_a": ["token-a", "token-b"]})
        self.assertEqual(self.provider.calls, [])

    def test_translate__reads_structured_data_by_its_own_rules_and_sets_its_language(self):
        # setup
        self.modes = {"field_a": "translate"}
        content = Content(
            field_a=[
                {
                    "@context": "https://schema.org",
                    "@type": "WebPage",
                    "name": "Titel A",
                    "inLanguage": "de",
                    "publisher": {"@type": "Organization", "name": "Name A"},
                }
            ]
        )

        # do it
        result = self._translator().translate(content, "en")

        # postcondition
        self.assertEqual(
            result,
            {
                "field_a": [
                    {
                        "@context": "https://schema.org",
                        "@type": "WebPage",
                        "name": "TITEL A",
                        "inLanguage": "en",
                        "publisher": {"@type": "Organization", "name": "Name A"},
                    }
                ]
            },
        )

    def test_translate__sends_the_html_of_an_html_block_as_html(self):
        # setup
        content = Content(blocks={"block-a": {"@type": "html", "html": "<p>Text A &amp; B</p>"}})

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(self.provider.calls[0][0], ["<p>Text A &amp; B</p>"])
        self.assertEqual(result["blocks"], {"block-a": {"@type": "html", "html": "<P>TEXT A &AMP; B</P>"}})

    def test_translate__does_not_send_the_block_order_to_the_service(self):
        # setup
        content = Content(blocks={"b1": {"title": "Hallo"}}, blocks_layout={"items": ["b1"]})

        # do it
        self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual([text for call in self.provider.calls for text in call[0]], ["Hallo"])

    def test_translate__leaves_the_order_out_when_the_blocks_never_came_back(self):
        # setup
        class Exploding(FieldExtractor):
            COMPANION_FIELDS = ("blocks_layout",)

            def handles(self, value):
                return isinstance(value, dict)

            def texts(self, value):
                raise RuntimeError("this field is broken")

            def rebuild(self, value, translated):
                return value

        registry = ExtractorRegistry([TextExtractor()])
        registry.register(Exploding())
        translator = ContentTranslator(translation_provider=self.provider, extractors=registry)
        content = Content(title="Titel", blocks={"b1": {}}, blocks_layout={"items": ["b1"]})

        # do it
        result = translator.translate(content, "EN")

        # postcondition
        self.assertEqual(result, {"title": "TITEL"})

    def test_translate__keeps_the_translation_when_postprocessing_fails(self):
        # setup
        content = Content(
            title="Titel",
            blocks={"b1": {"title": "Hallo"}},
            blocks_layout={"items": ["b1"]},
        )

        # do it
        with mock.patch(
            "interaktiv.translation.translator.postprocess_links",
            side_effect=RuntimeError("broken link data"),
        ):
            result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result["title"], "TITEL")
        self.assertEqual(result["blocks"], {"b1": {"title": "HALLO"}})
        self.assertEqual(result["blocks_layout"], {"items": ["b1"]})

    def test_translate__maps_metadata_values_instead_of_translating_them(self):
        # setup
        self.modes.update({"field_a": "mapping"})
        self.settings.get_metadata_mapping.return_value = {
            "field_a": {"Wert A": "value a", "Wert B": "value b"},
        }
        content = Content(title="Titel", field_a=("Wert A", "Wert X"))

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result["field_a"], ("value a", "Wert X"))
        # the mapped field never went to the provider
        sent = [text for call in self.provider.calls for text in call[0]]
        self.assertNotIn("Wert A", sent)

    def test_translate__maps_a_plain_string_metadata_field(self):
        # setup
        self.modes.update({"field_a": "mapping"})
        self.settings.get_metadata_mapping.return_value = {"field_a": {"Wert A": "value a"}}
        content = Content(title="Titel", field_a="Wert A")

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result["field_a"], "value a")

    def test_translate__reports_what_the_mapping_did_and_what_it_missed(self):
        # setup
        self.modes.update({"field_a": "mapping"})
        self.settings.get_metadata_mapping.return_value = {"field_a": {"Wert A": "value a"}}
        translator = self._translator()

        # do it
        translator.translate(Content(title="Titel", field_a=("Wert A", "Wert X")), "EN")
        first_report = list(translator.metadata_report)
        translator.translate(Content(title="Titel", field_a=("Wert A",)), "EN")
        second_report = list(translator.metadata_report)

        # postcondition
        self.assertEqual(
            first_report,
            [
                {"field": "field_a", "before": "Wert A", "after": "value a"},
                {"field": "field_a", "before": "Wert X", "after": None},
            ],
        )
        self.assertEqual(len(second_report), 1)

    def test_translate__skips_a_mapped_field_the_content_does_not_have(self):
        # setup
        self.modes.update({"field_a": "mapping"})
        self.settings.get_metadata_mapping.return_value = {"field_a": {"Wert A": "value a"}}

        # do it
        result = self._translator().translate(Content(title="Titel"), "EN")

        # postcondition
        self.assertNotIn("field_a", result)

    def test_translate__skips_a_mapped_field_that_is_empty_in_the_source(self):
        # setup
        self.modes.update({"field_a": "mapping", "field_b": "mapping"})
        self.settings.get_metadata_mapping.return_value = {"field_a": {"Wert A": "value a"}, "field_b": {}}
        content = Content(title="Titel", field_a=(), field_b="")

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertNotIn("field_a", result)
        self.assertNotIn("field_b", result)

    def test_translate__carries_copy_fields_over_unchanged(self):
        # setup
        self.modes.update({"field_a": "copy", "field_b": "copy", "field_c": "copy"})
        content = Content(title="Titel", field_a=("Wert A", "Wert B"), field_b="Wert C", field_c=42)
        translator = self._translator()

        # do it
        result = translator.translate(content, "EN")

        # postcondition
        self.assertEqual(result["field_a"], ("Wert A", "Wert B"))
        self.assertEqual(result["field_b"], "Wert C")
        self.assertEqual(result["field_c"], 42)
        sent = [text for call in self.provider.calls for text in call[0]]
        self.assertEqual(sent, ["Titel"])
        self.assertEqual(translator.copied_report, ["field_a", "field_b", "field_c"])

    def test_translate__copies_a_list_instead_of_sharing_it(self):
        # setup
        self.modes.update({"field_a": "copy"})
        content = Content(title="Titel", field_a=["Wert A"])

        # do it
        result = self._translator().translate(content, "EN")
        result["field_a"].append("Wert B")

        # postcondition
        self.assertEqual(content.field_a, ["Wert A"])

    def test_translate__copies_a_file_instead_of_sharing_it(self):
        # setup
        self.modes.update({"field_a": "copy", "field_b": "copy"})
        content = Content(
            title="Titel",
            field_a=NamedFile(data=b"Inhalt A", contentType="text/plain", filename="datei-a.txt"),
            field_b=NamedImage(data=GIF, contentType="image/gif", filename="bild-b.gif"),
        )
        translator = self._translator()

        # do it
        result = translator.translate(content, "EN")

        # postcondition
        for field_id in ("field_a", "field_b"):
            source, copied = getattr(content, field_id), result[field_id]
            self.assertIsNot(copied, source)
            self.assertIs(type(copied), type(source))
            self.assertEqual(copied.data, source.data)
            self.assertEqual(copied.filename, source.filename)
            self.assertEqual(copied.contentType, source.contentType)
        self.assertEqual(translator.copied_report, ["field_a", "field_b"])

    def test_translate__skips_copy_fields_that_are_missing_or_empty(self):
        # setup
        self.modes.update({"field_a": "copy", "field_b": "copy", "field_c": "copy"})
        content = Content(title="Titel", field_a=(), field_b=None)
        translator = self._translator()

        # do it
        result = translator.translate(content, "EN")

        # postcondition
        self.assertNotIn("field_a", result)
        self.assertNotIn("field_b", result)
        self.assertNotIn("field_c", result)
        self.assertEqual(translator.copied_report, [])

    def test_translate__skips_copy_fields_that_hold_no_plain_value(self):
        # setup
        self.modes.update({"field_a": "copy", "field_b": "copy"})
        content = Content(title="Titel", field_a=object(), field_b=[object()])

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertNotIn("field_a", result)
        self.assertNotIn("field_b", result)

    def test_translate__a_field_to_copy_is_not_mapped(self):
        # setup
        self.modes.update({"field_a": "copy"})
        self.settings.get_metadata_mapping.return_value = {"field_a": {"Wert A": "value a"}}
        content = Content(title="Titel", field_a=("Wert A",))

        # do it
        result = self._translator().translate(content, "EN")

        # postcondition
        self.assertEqual(result["field_a"], ("Wert A",))

    def test_translate__asks_for_the_mapping_of_the_resolved_direction(self):
        # do it
        self._translator().translate(Content(title="Titel"), "EN")

        # postcondition
        self.settings.get_metadata_mapping.assert_called_once_with("de", "EN")

    def test_translate__the_contents_own_language_beats_the_site_default(self):
        # do it
        self._translator().translate(Content(title="Title", language="fr"), "DE")

        # postcondition
        self.assertEqual(self.provider.calls[0][2], "fr")

    def test_translate__survives_without_any_source_language(self):
        # setup
        self.settings.default_source_language = None

        # do it
        result = self._translator().translate(Content(title="Titel"), "EN")

        # postcondition
        self.assertEqual(result["title"], "TITEL")
        self.settings.get_metadata_mapping.assert_called_once_with(None, "EN")

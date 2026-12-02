from unittest import TestCase

from interaktiv.translation.extractors import (
    BlocksExtractor,
    JSONListExtractor,
    TextExtractor,
    TextListExtractor,
    default_extractors,
)

SLATE_PAGE = {
    "b1": {
        "@type": "slate",
        "value": [{"type": "p", "children": [{"text": "Guten Tag"}]}],
        "plaintext": "Guten Tag",
    },
    "b2": {
        "@type": "image",
        "url": "/bilder/hero.jpg",
        "alt": "Ein Bild",
        "align": "full",
        "size": "l",
        "styles": {"role": "showcase", "surface": "subtle"},
    },
    "b3": {
        "@type": "listing",
        "headline": "Aktuelles",
        "querystring": {
            "query": [{"i": "portal_type", "o": "any", "v": ["News Item"]}],
            "sort_on": "effective",
        },
    },
}


class TestBlocksExtractor(TestCase):
    def test_texts__finds_prose_wherever_it_sits_in_the_tree(self):
        # do it
        texts = BlocksExtractor().texts(SLATE_PAGE)

        # postcondition
        self.assertEqual(sorted(texts), sorted(["<p>Guten Tag</p>", "Ein Bild", "Aktuelles"]))

    def test_texts__leaves_structure_alone(self):
        # do it
        texts = BlocksExtractor().texts(SLATE_PAGE)

        # postcondition
        for structural in ("/bilder/hero.jpg", "full", "l", "News Item", "effective", "slate"):
            self.assertNotIn(structural, texts)

    def test_rebuild__puts_every_answer_back_where_it_came_from(self):
        # setup
        extractor = BlocksExtractor()
        texts = extractor.texts(SLATE_PAGE)

        # do it
        rebuilt = extractor.rebuild(SLATE_PAGE, [text.upper() for text in texts])

        # postcondition
        self.assertEqual(rebuilt["b1"]["value"][0]["children"][0]["text"], "GUTEN TAG")
        self.assertEqual(rebuilt["b2"]["alt"], "EIN BILD")
        self.assertEqual(rebuilt["b3"]["headline"], "AKTUELLES")
        # structure untouched, and the original not mutated
        self.assertEqual(rebuilt["b2"]["url"], "/bilder/hero.jpg")
        self.assertEqual(rebuilt["b3"]["querystring"]["sort_on"], "effective")
        self.assertEqual(SLATE_PAGE["b2"]["alt"], "Ein Bild")

    def test_texts__skips_whitespace(self):
        # do it
        texts = BlocksExtractor().texts({"b": {"title": "   "}})

        # postcondition
        self.assertEqual(texts, [])

    def test_texts__never_reads_the_style_menus_values(self):
        # setup
        page = {
            "b": {
                "styles": {"role": "showcase", "surface": "subtle"},
                "people": [{"role": "Studienberatung"}],
            }
        }

        # do it
        texts = BlocksExtractor(["role", "surface"]).texts(page)

        # postcondition
        self.assertEqual(texts, ["Studienberatung"])

    def test_texts__reads_the_keys_it_was_given(self):
        # setup
        page = {"b": {"@type": "ownCard", "eyebrow": "Forschung", "profile_label": "Beratung"}}

        # do it
        stock_texts = BlocksExtractor().texts(page)
        configured_texts = BlocksExtractor(["eyebrow", "profile_label"]).texts(page)

        # postcondition
        self.assertEqual(stock_texts, ["Forschung"])
        self.assertEqual(sorted(configured_texts), ["Beratung", "Forschung"])

    def test_companions__the_layout_belongs_to_the_blocks_alone(self):
        # do it
        of_blocks = BlocksExtractor().companions("blocks")
        of_another_field = BlocksExtractor().companions("field_a")

        # postcondition
        self.assertEqual(of_blocks, ("blocks_layout",))
        self.assertEqual(of_another_field, ())


class TestJSONListExtractor(TestCase):
    def setUp(self):
        self.extractor = JSONListExtractor(["title"])
        self.entries = [
            {"title": "Titel A", "icon": "icon-a", "href": [{"@id": "/de/page-a", "title": "Seite A"}]},
            {"title": "Titel B", "icon": "icon-b"},
        ]

    def test_texts__reads_the_entries_by_the_prose_keys(self):
        # do it
        texts = self.extractor.texts(self.entries)

        # postcondition
        self.assertEqual(texts, ["Titel A", "Titel B"])

    def test_rebuild__puts_every_answer_back_and_keeps_the_rest(self):
        # do it
        rebuilt = self.extractor.rebuild(self.entries, ["Title A", "Title B"])

        # postcondition
        self.assertEqual(
            rebuilt,
            [
                {"title": "Title A", "icon": "icon-a", "href": [{"@id": "/de/page-a", "title": "Seite A"}]},
                {"title": "Title B", "icon": "icon-b"},
            ],
        )
        self.assertEqual(self.entries[0]["title"], "Titel A")

    def test_companions__has_none(self):
        # do it
        companions = self.extractor.companions("field_a")

        # postcondition
        self.assertEqual(companions, ())


class TestExtractorRegistry(TestCase):
    def test_for_value__reads_a_list_as_the_content_of_a_json_field(self):
        # do it
        extractor = default_extractors().for_value([{"title": "Titel A"}])

        # postcondition
        self.assertIsInstance(extractor, JSONListExtractor)

    def test_for_value__reads_a_mapping_as_blocks_and_a_string_as_text(self):
        # setup
        registry = default_extractors()

        # do it
        mapping_extractor = registry.for_value({"b": {}})
        string_extractor = registry.for_value("Hallo")

        # postcondition
        self.assertIsInstance(mapping_extractor, BlocksExtractor)
        self.assertIsInstance(string_extractor, TextExtractor)

    def test_for_value__answers_nothing_for_a_shape_it_does_not_know(self):
        # do it
        extractor = default_extractors().for_value(42)

        # postcondition
        self.assertIsNone(extractor)

    def test_register__lets_a_customer_shadow_a_stock_extractor(self):
        # setup
        class OwnText(TextExtractor):
            pass

        registry = default_extractors()

        # do it
        registry.register(OwnText())

        # postcondition
        self.assertIsInstance(registry.for_value("Hallo"), OwnText)


class TestTextListExtractor(TestCase):
    def test_handles__only_a_collection_of_strings(self):
        # do it
        of_strings = TextListExtractor().handles(("Wort A", "Wort B"))
        of_mappings = TextListExtractor().handles([{"title": "Titel A"}])
        a_string = TextListExtractor().handles("Wort A")

        # postcondition
        self.assertTrue(of_strings)
        self.assertFalse(of_mappings)
        self.assertFalse(a_string)

    def test_texts__sends_every_value_as_a_text_of_its_own(self):
        # do it
        texts = TextListExtractor().texts(["Wort A", " ", "A & B"])

        # postcondition
        self.assertEqual(texts, ["Wort A", "A &amp; B"])

    def test_rebuild__keeps_order_and_type(self):
        # do it
        as_tuple = TextListExtractor().rebuild(("Wort A", "Wort B"), ["Word A", "Word B"])
        as_list = TextListExtractor().rebuild(["Wort A", "Wort B"], ["Word A", "A &amp; B"])

        # postcondition
        self.assertEqual(as_tuple, ("Word A", "Word B"))
        self.assertEqual(as_list, ["Word A", "A & B"])

    def test_rebuild__keeps_the_first_of_values_that_share_a_translation(self):
        # do it
        rebuilt = TextListExtractor().rebuild(["Wort A", "Wort B", "Wort C"], ["Word A", "Word B", "Word A"])

        # postcondition
        self.assertEqual(rebuilt, ["Word A", "Word B"])

    def test_registry__does_not_read_a_list_of_strings_as_texts_by_its_value(self):
        # do it
        extractor = default_extractors().for_value(["token-a", "token-b"])

        # postcondition
        self.assertNotIsInstance(extractor, TextListExtractor)


class TestTextExtractor(TestCase):
    def test_texts__escapes_a_plain_string_for_the_html_reading_provider(self):
        # do it
        texts = TextExtractor().texts("a < b & 'c'")

        # postcondition
        self.assertEqual(texts, ["a &lt; b &amp; 'c'"])

    def test_rebuild__unescapes_the_answer(self):
        # do it
        rebuilt = TextExtractor().rebuild("", ["Here&#x27;s a picture"])

        # postcondition
        self.assertEqual(rebuilt, "Here's a picture")

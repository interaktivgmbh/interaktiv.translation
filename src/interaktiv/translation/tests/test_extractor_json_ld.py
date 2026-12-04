from unittest import TestCase

from interaktiv.translation.extractors import (
    BlocksExtractor,
    JSONLDExtractor,
    JSONListExtractor,
    default_extractors,
    is_json_ld,
)

CONTEXT = "https://schema.org"


def _upper(texts):
    return [text.upper() for text in texts]


def _translated(value):
    extractor = JSONLDExtractor()

    return extractor.rebuild(value, _upper(extractor.texts(value)))


class TestIsJSONLD(TestCase):
    def test_is_json_ld__an_object_of_schema_org_with_a_type(self):
        # do it
        with_context = is_json_ld({"@context": CONTEXT, "@type": "WebPage"})
        with_contexts = is_json_ld({"@context": [CONTEXT, {"key-a": "value-a"}], "@type": "WebPage"})

        # postcondition
        self.assertTrue(with_context)
        self.assertTrue(with_contexts)

    def test_is_json_ld__nothing_else(self):
        for value in (
            {"@type": "slate", "value": []},
            {"@context": CONTEXT},
            {"@context": "https://example.org", "@type": "WebPage"},
            {"items": []},
            "Text A",
            None,
        ):
            with self.subTest(value=value):
                # do it
                result = is_json_ld(value)

                # postcondition
                self.assertFalse(result)


class TestJSONLDExtractorHandles(TestCase):
    def test_handles__an_object_or_a_list_of_objects(self):
        # setup
        entry = {"@context": CONTEXT, "@type": "WebPage", "name": "Titel A"}

        # do it
        one = JSONLDExtractor().handles(entry)
        many = JSONLDExtractor().handles([entry, entry])

        # postcondition
        self.assertTrue(one)
        self.assertTrue(many)

    def test_handles__no_blocks_and_no_other_list(self):
        # do it
        blocks = JSONLDExtractor().handles({"block-a": {"@type": "slate", "plaintext": "Text A"}})
        other_list = JSONLDExtractor().handles([{"title": "Titel A"}])
        mixed_list = JSONLDExtractor().handles([{"@context": CONTEXT, "@type": "WebPage"}, {"title": "Titel A"}])
        empty_list = JSONLDExtractor().handles([])

        # postcondition
        self.assertFalse(blocks)
        self.assertFalse(other_list)
        self.assertFalse(mixed_list)
        self.assertFalse(empty_list)

    def test_registry__reads_structured_data_before_blocks_and_lists(self):
        # setup
        entry = {"@context": CONTEXT, "@type": "WebPage", "name": "Titel A"}
        registry = default_extractors()

        # do it
        for_one = registry.for_value(entry)
        for_many = registry.for_value([entry])
        for_blocks = registry.for_value({"block-a": {"@type": "slate"}})
        for_a_list = registry.for_value([{"title": "Titel A"}])

        # postcondition
        self.assertIsInstance(for_one, JSONLDExtractor)
        self.assertIsInstance(for_many, JSONLDExtractor)
        self.assertIsInstance(for_blocks, BlocksExtractor)
        self.assertIsInstance(for_a_list, JSONListExtractor)


class TestJSONLDExtractorRules(TestCase):
    def test_texts__does_not_go_by_the_prose_keys_of_the_site(self):
        # setup
        entry = {"@context": CONTEXT, "@type": "HowTo", "name": "Titel A", "yield": "Ergebnis A", "label": "token-a"}

        # do it
        texts = JSONLDExtractor().texts(entry)

        # postcondition
        self.assertEqual(texts, ["Titel A", "Ergebnis A"])

    def test_texts__the_name_of_an_unknown_type_is_a_proper_name(self):
        # setup
        entry = {"@context": CONTEXT, "@type": "TypeA", "name": "Name A", "description": "Text A"}

        # do it
        texts = JSONLDExtractor().texts(entry)

        # postcondition
        self.assertEqual(texts, ["Text A"])

    def test_texts__a_name_is_a_text_only_where_every_type_says_so(self):
        # setup
        entry = {"@context": CONTEXT, "@type": ["Event", "Organization"], "name": "Name A"}

        # do it
        texts = JSONLDExtractor().texts(entry)

        # postcondition
        self.assertEqual(texts, [])

    def test_texts__sends_marked_up_text_as_html_and_plain_text_escaped(self):
        # setup
        entry = {
            "@context": CONTEXT,
            "@type": "Answer",
            "text": "<p>Text A &amp; B</p>",
            "description": "Text A & B",
        }

        # do it
        texts = JSONLDExtractor().texts(entry)
        rebuilt = JSONLDExtractor().rebuild(entry, ["<p>Text C &amp; D</p>", "Text C &amp; D"])

        # postcondition
        self.assertEqual(texts, ["<p>Text A &amp; B</p>", "Text A &amp; B"])
        self.assertEqual(rebuilt["text"], "<p>Text C &amp; D</p>")
        self.assertEqual(rebuilt["description"], "Text C & D")

    def test_texts__reads_words_as_a_list_or_in_one_string(self):
        # setup
        as_list = {"@context": CONTEXT, "@type": "WebPage", "keywords": ["Wort A", "Wort B"]}
        as_string = {"@context": CONTEXT, "@type": "WebPage", "keywords": "Wort A, Wort B"}

        # do it
        from_list = JSONLDExtractor().texts(as_list)
        from_string = JSONLDExtractor().texts(as_string)

        # postcondition
        self.assertEqual(from_list, ["Wort A", "Wort B"])
        self.assertEqual(from_string, ["Wort A, Wort B"])

    def test_rebuild__leaves_the_source_alone(self):
        # setup
        entry = {"@context": CONTEXT, "@type": "WebPage", "name": "Titel A"}

        # do it
        rebuilt = JSONLDExtractor().rebuild(entry, ["Title A"])

        # postcondition
        self.assertEqual(rebuilt["name"], "Title A")
        self.assertEqual(entry["name"], "Titel A")

    def test_localized__sets_the_language_wherever_it_is_named(self):
        # setup
        entries = [
            {"@context": CONTEXT, "@type": "WebPage", "inLanguage": "de", "isPartOf": {"inLanguage": "de"}},
            {"@context": CONTEXT, "@type": "Event", "name": "Titel A"},
        ]

        # do it
        localized = JSONLDExtractor().localized(entries, "en")

        # postcondition
        self.assertEqual(localized[0]["inLanguage"], "en")
        self.assertEqual(localized[0]["isPartOf"]["inLanguage"], "en")
        self.assertEqual(localized[1], entries[1])
        self.assertEqual(entries[0]["inLanguage"], "de")


class TestJSONLDExtractorTypes(TestCase):
    """One entry per type the rich results know, as they are stored."""

    def test_faq_page__translates_question_and_answer(self):
        # setup
        entry = {
            "@context": CONTEXT,
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": "Frage A",
                    "acceptedAnswer": {"@type": "Answer", "text": "<p>Antwort A</p>"},
                }
            ],
        }

        # do it
        result = _translated(entry)

        # postcondition
        question = result["mainEntity"][0]
        self.assertEqual(question["name"], "FRAGE A")
        self.assertEqual(question["acceptedAnswer"]["text"], "<P>ANTWORT A</P>")

    def test_how_to__translates_its_texts_and_keeps_times_and_costs(self):
        # setup
        entry = {
            "@context": CONTEXT,
            "@type": "HowTo",
            "name": "Titel A",
            "description": "Text A",
            "totalTime": "PT30M",
            "estimatedCost": {"@type": "MonetaryAmount", "value": "20 EUR"},
            "yield": "Ergebnis A",
            "step": [{"@type": "HowToStep", "position": 1, "text": "Schritt A", "name": "Titel B"}],
            "supply": [{"@type": "HowToSupply", "name": "Material A"}],
            "tool": [{"@type": "HowToTool", "name": "Werkzeug A"}],
        }

        # do it
        result = _translated(entry)

        # postcondition
        self.assertEqual(result["name"], "TITEL A")
        self.assertEqual(result["description"], "TEXT A")
        self.assertEqual(result["yield"], "ERGEBNIS A")
        self.assertEqual(
            result["step"], [{"@type": "HowToStep", "position": 1, "text": "SCHRITT A", "name": "TITEL B"}]
        )
        self.assertEqual(result["supply"][0]["name"], "MATERIAL A")
        self.assertEqual(result["tool"][0]["name"], "WERKZEUG A")
        self.assertEqual(result["totalTime"], "PT30M")
        self.assertEqual(result["estimatedCost"], {"@type": "MonetaryAmount", "value": "20 EUR"})

    def test_web_page__translates_its_texts_and_keeps_names_and_addresses(self):
        # setup
        entry = {
            "@context": CONTEXT,
            "@type": "WebPage",
            "name": "Titel A",
            "description": "Text A",
            "url": "https://example.org/de/page-a",
            "inLanguage": "de",
            "keywords": ["Wort A", "Wort B"],
            "author": {"@type": "Person", "name": "Name A"},
            "publisher": {"@type": "Organization", "name": "Name B", "logo": {"@type": "ImageObject", "url": "u"}},
            "isPartOf": {"@type": "WebSite", "name": "Name C"},
            "about": "Thema A",
            "mentions": ["Wort C"],
            "copyrightHolder": {"@type": "Organization", "name": "Name D"},
            "copyrightYear": 2026,
        }

        # do it
        result = _translated(entry)

        # postcondition
        self.assertEqual(result["name"], "TITEL A")
        self.assertEqual(result["description"], "TEXT A")
        self.assertEqual(result["keywords"], ["WORT A", "WORT B"])
        self.assertEqual(result["about"], "THEMA A")
        self.assertEqual(result["mentions"], ["WORT C"])
        for key in ("url", "inLanguage", "author", "publisher", "isPartOf", "copyrightHolder", "copyrightYear"):
            self.assertEqual(result[key], entry[key])

    def test_article__translates_headline_and_description_and_keeps_the_author(self):
        for type_name in ("Article", "NewsArticle"):
            with self.subTest(type_name=type_name):
                # setup
                entry = {
                    "@context": CONTEXT,
                    "@type": type_name,
                    "headline": "Titel A",
                    "description": "Text A",
                    "image": ["https://example.org/image-a"],
                    "datePublished": "2026-01-01",
                    "author": [{"@type": "Person", "name": "Name A", "url": "https://example.org/a"}],
                }

                # do it
                result = _translated(entry)

                # postcondition
                self.assertEqual(result["headline"], "TITEL A")
                self.assertEqual(result["description"], "TEXT A")
                for key in ("image", "datePublished", "author"):
                    self.assertEqual(result[key], entry[key])

    def test_event__translates_name_and_description_and_keeps_the_place(self):
        # setup
        entry = {
            "@context": CONTEXT,
            "@type": "Event",
            "name": "Titel A",
            "description": "Text A",
            "startDate": "2026-01-01",
            "eventStatus": "https://schema.org/EventScheduled",
            "location": {
                "@type": "Place",
                "name": "Name A",
                "address": {"@type": "PostalAddress", "streetAddress": "Straße A 1", "addressCountry": "DE"},
            },
            "organizer": {"@type": "Organization", "name": "Name B"},
            "performer": [{"@type": "Person", "name": "Name C"}],
            "offers": {"@type": "Offer", "price": "10", "priceCurrency": "EUR"},
        }

        # do it
        result = _translated(entry)

        # postcondition
        self.assertEqual(result["name"], "TITEL A")
        self.assertEqual(result["description"], "TEXT A")
        for key in ("startDate", "eventStatus", "location", "organizer", "performer", "offers"):
            self.assertEqual(result[key], entry[key])

    def test_dataset__translates_its_texts_and_keeps_names_and_identifiers(self):
        # setup
        entry = {
            "@context": CONTEXT,
            "@type": "Dataset",
            "name": "Titel A",
            "description": "Text A",
            "keywords": ["Wort A"],
            "identifier": "id-a",
            "license": "https://example.org/license-a",
            "spatialCoverage": "Ort A",
            "measurementTechnique": "Verfahren A",
            "variableMeasured": ["Wert A", "Wert B"],
            "creator": [{"@type": "Person", "name": "Name A"}],
            "funder": [{"@type": "Organization", "name": "Name B"}],
            "distribution": [{"@type": "DataDownload", "contentUrl": "https://example.org/a", "encodingFormat": "CSV"}],
            "includedInDataCatalog": {"@type": "DataCatalog", "name": "Name C"},
        }

        # do it
        result = _translated(entry)

        # postcondition
        self.assertEqual(result["name"], "TITEL A")
        self.assertEqual(result["description"], "TEXT A")
        self.assertEqual(result["keywords"], ["WORT A"])
        self.assertEqual(result["measurementTechnique"], "VERFAHREN A")
        self.assertEqual(result["variableMeasured"], ["WERT A", "WERT B"])
        for key in (
            "identifier",
            "license",
            "spatialCoverage",
            "creator",
            "funder",
            "distribution",
            "includedInDataCatalog",
        ):
            self.assertEqual(result[key], entry[key])

    def test_research_project__translates_its_texts_and_the_roles_and_keeps_names(self):
        # setup
        entry = {
            "@context": CONTEXT,
            "@type": "ResearchProject",
            "name": "Titel A",
            "description": "Text A",
            "keywords": ["Wort A"],
            "funder": [{"@type": "Organization", "name": "Name A"}],
            "funding": [{"@type": "Grant", "name": "Name B", "identifier": "id-a"}],
            "member": [{"@type": "Person", "name": "Name C", "jobTitle": "Rolle A"}],
            "parentOrganization": {"@type": "Organization", "name": "Name D"},
        }

        # do it
        result = _translated(entry)

        # postcondition
        self.assertEqual(result["name"], "TITEL A")
        self.assertEqual(result["description"], "TEXT A")
        self.assertEqual(result["keywords"], ["WORT A"])
        self.assertEqual(result["member"], [{"@type": "Person", "name": "Name C", "jobTitle": "ROLLE A"}])
        for key in ("funder", "funding", "parentOrganization"):
            self.assertEqual(result[key], entry[key])

    def test_job_posting__translates_title_description_and_country_and_keeps_the_rest(self):
        # setup
        entry = {
            "@context": CONTEXT,
            "@type": "JobPosting",
            "title": "Titel A",
            "description": "<p>Text A</p>",
            "datePosted": "2026-01-01",
            "employmentType": ["FULL_TIME"],
            "applicantLocationRequirements": [{"@type": "Country", "name": "Land A"}],
            "hiringOrganization": {"@type": "Organization", "name": "Name A"},
            "jobLocation": {"@type": "Place", "address": {"@type": "PostalAddress", "addressLocality": "Ort A"}},
            "baseSalary": {
                "@type": "MonetaryAmount",
                "currency": "EUR",
                "value": {"@type": "QuantitativeValue", "value": "1000", "unitText": "MONTH"},
            },
        }

        # do it
        result = _translated(entry)

        # postcondition
        self.assertEqual(result["title"], "TITEL A")
        self.assertEqual(result["description"], "<P>TEXT A</P>")
        self.assertEqual(result["applicantLocationRequirements"], [{"@type": "Country", "name": "LAND A"}])
        for key in ("datePosted", "employmentType", "hiringOrganization", "jobLocation", "baseSalary"):
            self.assertEqual(result[key], entry[key])

    def test_organization__translates_the_description_only(self):
        # setup
        entry = {
            "@context": CONTEXT,
            "@type": "Organization",
            "name": "Name A",
            "description": "Text A",
            "telephone": "+49 0000 0",
            "email": "a@example.org",
            "address": {"@type": "PostalAddress", "streetAddress": "Straße A 1"},
            "sameAs": ["https://example.org/a"],
        }

        # do it
        result = _translated(entry)

        # postcondition
        self.assertEqual(result, {**entry, "description": "TEXT A"})

    def test_person__translates_description_and_job_title_inside_the_profile_page(self):
        # setup
        entry = {
            "@context": CONTEXT,
            "@type": "ProfilePage",
            "mainEntity": {
                "@type": "Person",
                "name": "Name A",
                "description": "Text A",
                "jobTitle": "Rolle A",
                "email": "a@example.org",
                "address": {"@type": "PostalAddress", "addressLocality": "Ort A"},
            },
        }

        # do it
        result = _translated(entry)

        # postcondition
        self.assertEqual(result["mainEntity"], {**entry["mainEntity"], "description": "TEXT A", "jobTitle": "ROLLE A"})

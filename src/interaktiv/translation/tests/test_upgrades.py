import json
from unittest import TestCase as UnitTestCase

import plone.api as api
from plone.registry import Record, field
from plone.registry.interfaces import IRegistry
from plone.schema import JSONField
from zope.component import getUtility

from interaktiv.translation.helpers.encryption import is_encrypted
from interaktiv.translation.helpers.field_selection import LINK_FIELDS
from interaktiv.translation.registry.translation import ITranslationSettings
from interaktiv.translation.settings import Settings
from interaktiv.translation.testing import INTERAKTIV_TRANSLATION_INTEGRATION_TESTING, TestCase
from interaktiv.translation.upgrades import (
    v1000_to_v1001,
    v1001_to_v1002,
    v1002_to_v1003,
    v1003_to_v1004,
    v1004_to_v1005,
    v1005_to_v1006,
    v1006_to_v1007,
    v1007_to_v1008,
)
from interaktiv.translation.upgrades.v1000_to_v1001 import (
    MAPPING_RECORD,
    REMOVED_RECORDS,
    SOURCE_LANGUAGE_RECORD,
    TARGET_LANGUAGES_RECORD,
    csv_to_mapping,
)


EXCLUDED_TYPES_RECORD = f"{ITranslationSettings.__identifier__}.excluded_types"
API_KEY_RECORD = f"{ITranslationSettings.__identifier__}.api_key"
LINK_FIELDS_RECORD = f"{ITranslationSettings.__identifier__}.link_fields"
COPIED_FIELDS_RECORD = f"{ITranslationSettings.__identifier__}.copied_fields"
SELECTION_RECORD = f"{ITranslationSettings.__identifier__}.metadata_selection"
SELECTION_SCHEMA_1001 = json.dumps(
    {
        "type": "object",
        "additionalProperties": {"type": "array", "items": {"type": "string", "minLength": 1}, "uniqueItems": True},
    }
)


class TestUpgradeV1000ToV1001(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.registry = getUtility(IRegistry)

    def _install_1000_record(self, value: str) -> None:
        # the record as 1.0.0a1 left it: CSV text
        self.registry.records[MAPPING_RECORD] = Record(field.Text(title="Metadata mapping"), value)

    def test_upgrade__is_registered_for_the_profile(self):
        # do it
        steps = api.portal.get_tool("portal_setup").listUpgrades("interaktiv.translation:default", show_old=True)

        # postcondition
        self.assertIn(("1000", "1001"), [(step["ssource"], step["sdest"]) for step in steps])

    def test_upgrade__turns_the_csv_text_into_the_json_field(self):
        # setup
        self._install_1000_record("[field_a]\nde, en, fr\nWert A, value a, valeur a\nWert B, value b,")

        # precondition
        self.assertIsInstance(self.registry.records[MAPPING_RECORD].field, field.Text)

        # do it
        v1000_to_v1001.upgrade(None)

        # postcondition
        self.assertIsInstance(self.registry.records[MAPPING_RECORD].field, JSONField)
        self.assertEqual(
            self.registry[MAPPING_RECORD],
            {
                "field_a": [
                    {"de": "Wert A", "en": "value a", "fr": "valeur a"},
                    {"de": "Wert B", "en": "value b"},
                ]
            },
        )

    def test_upgrade__leaves_an_empty_mapping_for_empty_text(self):
        # setup
        self._install_1000_record("")

        # do it
        v1000_to_v1001.upgrade(None)

        # postcondition
        self.assertIsInstance(self.registry.records[MAPPING_RECORD].field, JSONField)
        self.assertEqual(self.registry[MAPPING_RECORD], {})

    def test_upgrade__keeps_a_mapping_that_is_json_already(self):
        # setup
        mapping = {"field_a": [{"de": "Wert A", "en": "value a"}]}
        self.registry[MAPPING_RECORD] = mapping

        # do it
        v1000_to_v1001.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[MAPPING_RECORD], mapping)

    def test_upgrade__keeps_the_target_languages_the_site_has(self):
        # setup
        api.portal.get_tool("portal_languages").addSupportedLanguage("fr")
        self.registry.records[TARGET_LANGUAGES_RECORD] = Record(field.List(value_type=field.TextLine()), ["fr", "it"])

        # do it
        v1000_to_v1001.upgrade(None)

        # postcondition
        self.assertIsInstance(self.registry.records[TARGET_LANGUAGES_RECORD].field.value_type, field.Choice)
        self.assertEqual(self.registry[TARGET_LANGUAGES_RECORD], ["fr"])

    def test_upgrade__keeps_the_excluded_types(self):
        # setup
        self.registry.records[EXCLUDED_TYPES_RECORD] = Record(
            field.List(value_type=field.TextLine()), ["Image", "type_unknown"]
        )

        # do it
        v1000_to_v1001.upgrade(None)

        # postcondition
        self.assertIsInstance(self.registry.records[EXCLUDED_TYPES_RECORD].field.value_type, field.Choice)
        self.assertEqual(self.registry[EXCLUDED_TYPES_RECORD], ["Image", "type_unknown"])

    def test_upgrade__encrypts_a_key_stored_in_plain_text(self):
        # setup
        self.registry.records._values[API_KEY_RECORD] = "key-value-a"

        # do it
        v1000_to_v1001.upgrade(None)

        # postcondition
        self.assertTrue(is_encrypted(self.registry[API_KEY_RECORD]))
        self.assertEqual(Settings().api_key, "key-value-a")

    def test_upgrade__adds_the_link_fields_to_the_sites_own(self):
        # setup
        self.registry[LINK_FIELDS_RECORD] = ["field_a"]

        # do it
        v1000_to_v1001.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[LINK_FIELDS_RECORD], ["field_a", *LINK_FIELDS])

    def test_upgrade__takes_the_link_fields_out_of_the_copied_ones(self):
        # setup
        self.registry[COPIED_FIELDS_RECORD] = ["field_a", *LINK_FIELDS]

        # do it
        v1000_to_v1001.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[COPIED_FIELDS_RECORD], ["field_a"])

    def test_upgrade__removes_the_source_language_setting(self):
        # setup
        self.registry.records[SOURCE_LANGUAGE_RECORD] = Record(field.TextLine(), "de")

        # do it
        v1000_to_v1001.upgrade(None)

        # postcondition
        self.assertNotIn(SOURCE_LANGUAGE_RECORD, self.registry.records)

    def test_upgrade__removes_the_old_field_lists(self):
        # setup
        for record_name in REMOVED_RECORDS[1:]:
            self.registry.records[record_name] = Record(field.List(value_type=field.TextLine()), ["field_a"])

        # do it
        v1000_to_v1001.upgrade(None)

        # postcondition
        for record_name in REMOVED_RECORDS:
            self.assertNotIn(record_name, self.registry.records)


class TestCsvToMapping(UnitTestCase):
    def test_csv_to_mapping__reads_every_section(self):
        # setup
        table = "[field_a]\nde, en\nWert A, value a\n\n[field_b]\nde; en\nWert B; value b\n"

        # do it
        mapping = csv_to_mapping(table)

        # postcondition
        self.assertEqual(
            mapping,
            {
                "field_a": [{"de": "Wert A", "en": "value a"}],
                "field_b": [{"de": "Wert B", "en": "value b"}],
            },
        )

    def test_csv_to_mapping__keeps_a_quoted_value_with_the_delimiter(self):
        # do it
        mapping = csv_to_mapping('[field_a]\nde,en\n"Wert A, Wert B",value a')

        # postcondition
        self.assertEqual(mapping, {"field_a": [{"de": "Wert A, Wert B", "en": "value a"}]})

    def test_csv_to_mapping__drops_a_column_that_is_no_language_or_named_twice(self):
        # do it
        mapping = csv_to_mapping("[field_a]\nde, Deutsch, en, DE\nWert A, Wert B, value a, Wert C")

        # postcondition
        self.assertEqual(mapping, {"field_a": [{"de": "Wert A", "en": "value a"}]})

    def test_csv_to_mapping__leaves_out_rows_and_sections_without_values(self):
        # do it
        mapping = csv_to_mapping("verirrt\n[field_a]\nde, en\n,\n[field_b]\nde, en")

        # postcondition
        self.assertEqual(mapping, {})


class TestUpgradeV1001ToV1002(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.registry = getUtility(IRegistry)

    def _install_1001_record(self, value: dict) -> None:
        # the record as 1001 left it: a list of fields per content type
        self.registry.records[SELECTION_RECORD] = Record(
            field.JSONField(title="Fields per content type", schema=SELECTION_SCHEMA_1001), value
        )

    def test_upgrade__is_registered_for_the_profile(self):
        # do it
        steps = api.portal.get_tool("portal_setup").listUpgrades("interaktiv.translation:default", show_old=True)

        # postcondition
        self.assertIn(("1001", "1002"), [(step["ssource"], step["sdest"]) for step in steps])

    def test_upgrade__names_how_each_chosen_field_goes_along(self):
        # setup
        self._install_1001_record({"Document": ["subjects", "rights"]})

        # do it
        v1001_to_v1002.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[SELECTION_RECORD], {"Document": {"subjects": "copy", "rights": "translate"}})

    def test_upgrade__leaves_a_field_that_takes_the_new_form(self):
        # setup
        self._install_1001_record({"Document": ["rights"]})

        # do it
        v1001_to_v1002.upgrade(None)
        self.registry[SELECTION_RECORD] = {"Document": {"rights": "copy"}}
        with self.assertRaises(Exception):
            self.registry[SELECTION_RECORD] = {"Document": ["rights"]}

    def test_upgrade__goes_by_the_fields_the_site_takes_over_unchanged(self):
        # setup
        self.registry[COPIED_FIELDS_RECORD] = ["rights"]
        self._install_1001_record({"Document": ["rights"]})

        # do it
        v1001_to_v1002.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[SELECTION_RECORD], {"Document": {"rights": "copy"}})

    def test_upgrade__drops_what_needs_no_choice_or_is_gone(self):
        # setup
        self._install_1001_record({"Document": ["title", "field_a", "rights"], "type_a": ["field_a"]})

        # do it
        v1001_to_v1002.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[SELECTION_RECORD], {"Document": {"rights": "translate"}, "type_a": {}})

    def test_upgrade__keeps_a_choice_that_names_the_modes_already(self):
        # setup
        selection = {"Document": {"rights": "copy"}}
        self.registry[SELECTION_RECORD] = selection

        # do it
        v1001_to_v1002.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[SELECTION_RECORD], selection)


class TestUpgradeV1002ToV1003(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.registry = getUtility(IRegistry)
        self.record = f"{ITranslationSettings.__identifier__}.target_variants"

    def test_upgrade__is_registered_for_the_profile(self):
        # do it
        steps = api.portal.get_tool("portal_setup").listUpgrades("interaktiv.translation:default", show_old=True)

        # postcondition
        self.assertIn(("1002", "1003"), [(step["ssource"], step["sdest"]) for step in steps])

    def test_upgrade__adds_the_record_of_the_language_variants(self):
        # setup
        del self.registry.records[self.record]

        # do it
        v1002_to_v1003.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[self.record], [])

    def test_upgrade__keeps_what_is_stored(self):
        # setup
        key = f"{ITranslationSettings.__identifier__}.glossary_ids"
        self.registry[key] = {"en": "glossary-a"}
        del self.registry.records[self.record]

        # do it
        v1002_to_v1003.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[key], {"en": "glossary-a"})


class TestUpgradeV1003ToV1004(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.registry = getUtility(IRegistry)
        self.record = f"{ITranslationSettings.__identifier__}.style_ids"

    def test_upgrade__is_registered_for_the_profile(self):
        # do it
        steps = api.portal.get_tool("portal_setup").listUpgrades("interaktiv.translation:default", show_old=True)

        # postcondition
        self.assertIn(("1003", "1004"), [(step["ssource"], step["sdest"]) for step in steps])

    def test_upgrade__adds_the_record_of_the_style_rule_ids(self):
        # setup
        del self.registry.records[self.record]

        # do it
        v1003_to_v1004.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[self.record], {})

    def test_upgrade__keeps_what_is_stored(self):
        # setup
        key = f"{ITranslationSettings.__identifier__}.glossary_ids"
        self.registry[key] = {"en": "glossary-a"}
        del self.registry.records[self.record]

        # do it
        v1003_to_v1004.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[key], {"en": "glossary-a"})


class TestUpgradeV1004ToV1005(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.registry = getUtility(IRegistry)
        self.record = f"{ITranslationSettings.__identifier__}.style_profile_id"

    def test_upgrade__is_registered_for_the_profile(self):
        # do it
        steps = api.portal.get_tool("portal_setup").listUpgrades("interaktiv.translation:default", show_old=True)

        # postcondition
        self.assertIn(("1004", "1005"), [(step["ssource"], step["sdest"]) for step in steps])

    def test_upgrade__adds_the_record_of_the_style_profile(self):
        # setup
        del self.registry.records[self.record]

        # do it
        v1004_to_v1005.upgrade(None)

        # postcondition
        self.assertFalse(self.registry[self.record])

    def test_upgrade__keeps_what_is_stored(self):
        # setup
        key = f"{ITranslationSettings.__identifier__}.style_ids"
        self.registry[key] = {"en": "style-a"}
        del self.registry.records[self.record]

        # do it
        v1004_to_v1005.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[key], {"en": "style-a"})


class TestUpgradeV1005ToV1006(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.registry = getUtility(IRegistry)
        self.record = f"{ITranslationSettings.__identifier__}.translation_context"

    def test_upgrade__is_registered_for_the_profile(self):
        # do it
        steps = api.portal.get_tool("portal_setup").listUpgrades("interaktiv.translation:default", show_old=True)

        # postcondition
        self.assertIn(("1005", "1006"), [(step["ssource"], step["sdest"]) for step in steps])

    def test_upgrade__adds_the_record_of_the_context(self):
        # setup
        del self.registry.records[self.record]

        # do it
        v1005_to_v1006.upgrade(None)

        # postcondition
        self.assertFalse(self.registry[self.record])

    def test_upgrade__keeps_what_is_stored(self):
        # setup
        key = f"{ITranslationSettings.__identifier__}.style_profile_id"
        self.registry[key] = "profile-a"
        del self.registry.records[self.record]

        # do it
        v1005_to_v1006.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[key], "profile-a")


class TestUpgradeV1006ToV1007(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.registry = getUtility(IRegistry)
        self.profile = f"{ITranslationSettings.__identifier__}.style_profile_id"
        self.context = f"{ITranslationSettings.__identifier__}.translation_context"
        # as the records were added before: an empty text is no value, None is of the wrong type
        self.registry.records[self.profile] = Record(
            field.TextLine(title="Title A", default="", missing_value="", required=False), "profile-a"
        )
        self.registry.records[self.context] = Record(
            field.Text(title="Title B", default="", missing_value="", required=False), "Context A"
        )

    def test_upgrade__is_registered_for_the_profile(self):
        # do it
        steps = api.portal.get_tool("portal_setup").listUpgrades("interaktiv.translation:default", show_old=True)

        # postcondition
        self.assertIn(("1006", "1007"), [(step["ssource"], step["sdest"]) for step in steps])

    def test_upgrade__keeps_what_is_stored(self):
        # do it
        v1006_to_v1007.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[self.profile], "profile-a")
        self.assertEqual(self.registry[self.context], "Context A")

    def test_upgrade__lets_the_records_be_stored_empty(self):
        # precondition
        with self.assertRaises(Exception):
            self.registry[self.profile] = None

        # do it
        v1006_to_v1007.upgrade(None)
        self.registry[self.profile] = None
        self.registry[self.context] = None

        # postcondition
        self.assertIsNone(self.registry[self.profile])
        self.assertIsNone(self.registry[self.context])


class TestUpgradeV1007ToV1008(TestCase):
    layer = INTERAKTIV_TRANSLATION_INTEGRATION_TESTING

    def setUp(self) -> None:
        super().setUp()
        self.registry = getUtility(IRegistry)
        self.record = f"{ITranslationSettings.__identifier__}.translation_memory_ids"

    def test_upgrade__is_registered_for_the_profile(self):
        # do it
        steps = api.portal.get_tool("portal_setup").listUpgrades("interaktiv.translation:default", show_old=True)

        # postcondition
        self.assertIn(("1007", "1008"), [(step["ssource"], step["sdest"]) for step in steps])

    def test_upgrade__adds_the_record_of_the_translation_memory_ids(self):
        # setup
        del self.registry.records[self.record]

        # do it
        v1007_to_v1008.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[self.record], {})

    def test_upgrade__keeps_what_is_stored(self):
        # setup
        key = f"{ITranslationSettings.__identifier__}.translation_context"
        self.registry[key] = "Context A"
        del self.registry.records[self.record]

        # do it
        v1007_to_v1008.upgrade(None)

        # postcondition
        self.assertEqual(self.registry[key], "Context A")

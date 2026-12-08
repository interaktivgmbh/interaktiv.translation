import json
from typing import Dict, List, Optional

from plone.autoform import directives
from plone.schema import JSONField
from plone.supermodel import model
from zope import schema
from zope.globalrequest import getRequest
from zope.i18n import translate
from zope.interface import Interface, Invalid

from interaktiv.translation import _
from interaktiv.translation.helpers.field_selection import (
    ALWAYS_FIELDS,
    COPIED_FIELDS,
    EXCLUDED_FIELDS,
    LINK_FIELDS,
    METADATA_SELECTION_JSON_SCHEMA,
)
from interaktiv.translation.helpers.metadata import METADATA_MAPPING_JSON_SCHEMA, validate_metadata_mapping

DEFAULT_BLOCK_TEXT_KEYS = [
    "title",
    "description",
    "text",
    "plaintext",
    "value",
    "label",
    "alt",
    "caption",
    "quote",
    "buttonText",
    "subtitle",
    "headline",
    "heading",
    "eyebrow",
    "lede",
    "body",
    "summary",
]
DEFAULT_BLOCK_LINK_FIELDS = ["url", "href", "preview_image", "@id"]
DEFAULT_EXCLUDED_TYPES = []

# {target_language: id}: the glossary of the direction from the site's default language, or the style
# rule list of the target language
GLOSSARY_IDS_JSON_SCHEMA = json.dumps(
    {
        "type": "object",
        "propertyNames": {"pattern": "^[A-Za-z]{2,3}([-_][A-Za-z0-9]{2,8})?$"},
        "additionalProperties": {"type": "string", "minLength": 1},
    }
)


def base_language(code: str) -> str:
    return (code or "").replace("_", "-").split("-")[0].lower()


def validate_target_variants(value: Optional[List[str]]) -> bool:
    chosen: Dict[str, str] = {}
    for variant in value or []:
        base = base_language(variant)
        if base in chosen:
            problem = _(
                "Only one variant per language: ${first} and ${second} are both chosen.",
                mapping={"first": chosen[base], "second": variant},
            )
            raise Invalid(translate(problem, context=getRequest()))
        chosen[base] = variant

    return True


class ITranslationSettings(Interface):
    model.fieldset(
        "provider_options",
        label=_("Translation Service"),
        fields=[
            "target_languages",
            "provider",
            "api_url",
            "api_key",
            "target_variants",
            "glossary_ids",
            "style_ids",
            "translation_memory_ids",
            "style_profile_id",
            "translation_context",
        ],
    )

    # a choice of several that does not take the focus of the form (see docs/decisions.md)
    directives.widget("target_languages", frontendOptions={"widget": "translation_choices"})
    target_languages = schema.List(
        title=_("Offered target languages"),
        description=_(
            "The site languages an editor may translate into. A language left out does not "
            "show in the translation menu. Empty offers every site language."
        ),
        value_type=schema.Choice(vocabulary="interaktiv.translation.SiteLanguages"),
        default=[],
        missing_value=[],
        required=False,
    )

    provider = schema.Choice(
        title=_("Translation service"),
        description=_("Which service translates. Only DeepL ships with this add-on."),
        vocabulary="interaktiv.translation.Providers",
        default="deepl",
        required=False,
    )

    api_url = schema.TextLine(
        title=_("DeepL API URL"),
        description=_("Only for a proxy or a self-hosted endpoint. Empty means the host that matches the key."),
        required=False,
    )

    # the key never goes to the browser (controlpanels/api_key.py); its widget tests the connection
    directives.widget("api_key", frontendOptions={"widget": "translation_api_key"})
    api_key = schema.Password(
        title=_("DeepL API key"),
        description=_(
            "Found in the DeepL account under “Account → API keys”. Stored encrypted and only used on the server."
        ),
        required=False,
    )

    directives.widget("target_variants", frontendOptions={"widget": "translation_choices"})
    target_variants = schema.List(
        title=_("Language variants"),
        description=_(
            "Which variant of a language the service translates into, as British or American "
            "English. Offered is what the service names for the stored key. A variant chosen "
            "here counts for every site language of its language (en, en-au); without one, "
            "the code of the site language is sent as it is. At most one variant per language."
        ),
        value_type=schema.Choice(vocabulary="interaktiv.translation.TargetVariants"),
        default=[],
        missing_value=[],
        constraint=validate_target_variants,
        required=False,
    )

    glossary_ids = JSONField(
        title=_("DeepL glossary IDs"),
        description=_(
            "Optional, one ID per direction: a DeepL glossary is always for one language pair. It sets how "
            "terms are translated, as proper names, the names of institutes or fixed titles. The glossaries "
            "are kept in the DeepL account; here only their IDs are named (e.g. "
            "4b1b0f1c-9d7a-4b6e-9a0a-3f2c8f0e51d7). For the keywords the metadata mapping counts instead."
        ),
        schema=GLOSSARY_IDS_JSON_SCHEMA,
        widget="translation_glossary_ids",
        default={},
        missing_value={},
        required=False,
    )

    style_ids = JSONField(
        title=_("DeepL style rule IDs"),
        description=_(
            "Optional, one ID per target language: a DeepL style rule list sets how the translated text "
            "is written, as the format of dates and numbers, punctuation or tone. The lists are kept "
            "in the DeepL account; here only their IDs are named. A list belongs to one language and "
            "counts whatever language is translated from."
        ),
        schema=GLOSSARY_IDS_JSON_SCHEMA,
        widget="translation_style_ids",
        default={},
        missing_value={},
        required=False,
    )

    translation_memory_ids = JSONField(
        title=_("DeepL translation memory IDs"),
        description=_(
            "Optional, one ID per direction: a DeepL translation memory holds sentences that were translated "
            "and approved before, from one language into one or several others; DeepL takes them over for "
            "the same or a similar sentence. The translation memories are kept in the DeepL account; here "
            "only their IDs are named."
        ),
        schema=GLOSSARY_IDS_JSON_SCHEMA,
        widget="translation_memory_ids",
        default={},
        missing_value={},
        required=False,
    )

    directives.widget("style_profile_id", frontendOptions={"widget": "translation_style_profile"})
    style_profile_id = schema.TextLine(
        title=_("DeepL style profile ID"),
        description=_(
            "Optional: a DeepL style profile bundles the glossaries, style rule lists and translation "
            "memories of the DeepL account under one ID; DeepL applies to each text what fits its "
            "languages. With a profile named here, the glossary IDs and style rule IDs above are not sent: "
            "DeepL takes either the profile or the single IDs."
        ),
        required=False,
    )

    translation_context = schema.Text(
        title=_("Context for the translation"),
        description=_(
            "Optional: text that describes the site, its subject and its readers, written in the default "
            "language. It is sent along with every translation and is not translated itself; DeepL uses it "
            "to decide ambiguous words and does not count it as translated characters. Describe, do not "
            "instruct: “Website of a research centre for energy and climate, for scientists and the "
            "public” helps, “translate formally” does not. Instructions belong into the style rules."
        ),
        required=False,
    )

    model.fieldset(
        "translation_metadata_field_selection",
        label=_("Fields per content type"),
        fields=[
            "metadata_selection",
        ],
    )

    metadata_selection = JSONField(
        title=_("Fields per content type"),
        description=_(
            "Sets per content type which fields go along into the translation, and whether "
            "a field is translated or taken over as it is. Only fields filled in on the page "
            "count. Only a text can be translated; a field with values in the metadata "
            "mapping goes through the mapping."
        ),
        schema=METADATA_SELECTION_JSON_SCHEMA,
        widget="translation_metadata_selection",
        default={},
        missing_value={},
        required=False,
    )

    model.fieldset(
        "translation_metadata_mapping",
        label=_("Metadata Mapping"),
        fields=[
            "metadata_mapping_table",
        ],
    )

    metadata_mapping_table = JSONField(
        title=_("Metadata mapping"),
        description=_(
            "Fixed translations for the values of metadata fields, per field one row per "
            "value with one entry per language. An empty or missing language keeps the "
            "value of the source language."
        ),
        schema=METADATA_MAPPING_JSON_SCHEMA,
        widget="translation_metadata_mapping",
        default={},
        missing_value={},
        constraint=validate_metadata_mapping,
        required=False,
    )

    model.fieldset(
        "translation_advanced_settings",
        label=_("Advanced Settings"),
        fields=[
            "excluded_fields",
            "always_fields",
            "copied_fields",
            "link_fields",
            "block_link_fields",
            "block_text_keys",
            "excluded_types",
        ],
    )

    excluded_fields = schema.List(
        title=_("Fields never translated"),
        description=_(
            "Fields that never go into a translation and are not listed per content type: "
            "they belong to the object, not to its language. Named as in the schema, one per "
            "line, for every content type."
        ),
        value_type=schema.TextLine(),
        default=list(EXCLUDED_FIELDS),
        missing_value=[],
        required=False,
    )

    always_fields = schema.List(
        title=_("Fields always translated"),
        description=_(
            "Fields that always go into a translation and cannot be left out per content "
            "type; they come first in the list. Named as in the schema, one per line. The "
            "main field of a type, as the image of an image, always goes along too."
        ),
        value_type=schema.TextLine(),
        default=list(ALWAYS_FIELDS),
        missing_value=[],
        required=False,
    )

    copied_fields = schema.List(
        title=_("Fields taken over unchanged"),
        description=_(
            "Fields taken over as they are where their kind would have them translated: "
            "text that is no prose, as an address or a project number. Named as in the "
            "schema, one per line, for every content type. Such a field cannot be chosen to "
            "be translated for a content type. A field still only goes along when it is "
            "chosen for the content type."
        ),
        value_type=schema.TextLine(),
        default=list(COPIED_FIELDS),
        missing_value=[],
        required=False,
    )

    link_fields = schema.List(
        title=_("Link fields of the content type"),
        description=_(
            "Fields of your content types that hold a link, one per line, as the address "
            "of a link. Taken over, not translated; an internal link points at the "
            "translation of its target where there is one. Links inside blocks are found "
            "on their own."
        ),
        value_type=schema.TextLine(),
        default=list(LINK_FIELDS),
        missing_value=[],
        required=False,
    )

    block_link_fields = schema.List(
        title=_("Link keys inside blocks"),
        description=_(
            "Which keys of a block hold a link to other content. The default is what "
            "Plone itself watches for link integrity, plus the key an object browser "
            "writes. A block type of your own may need its own keys named here."
        ),
        value_type=schema.TextLine(),
        default=DEFAULT_BLOCK_LINK_FIELDS,
        missing_value=[],
        required=False,
    )

    block_text_keys = schema.List(
        title=_("Prose keys inside blocks"),
        description=_(
            "Which keys of a block hold text to translate. Only the key tells a sentence "
            "apart from a token the front end reads, so a block type of your own needs its "
            "own keys named here, or its text stays in the source language. A JSON field "
            "chosen to be translated is read by the same keys: where such a key holds a token "
            "there, take the field over instead. Structured data of schema.org (JSON-LD) is "
            "read by rules of its own, whatever is named here."
        ),
        value_type=schema.TextLine(),
        default=DEFAULT_BLOCK_TEXT_KEYS,
        missing_value=[],
        required=False,
    )

    excluded_types = schema.List(
        title=_("Content types not translated by machine"),
        description=_("Content of these types is never offered for machine translation."),
        value_type=schema.Choice(vocabulary="interaktiv.translation.ContentTypes"),
        default=DEFAULT_EXCLUDED_TYPES,
        missing_value=[],
        required=False,
    )

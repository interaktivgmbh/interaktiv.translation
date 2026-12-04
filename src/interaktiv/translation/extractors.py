import copy
import html
import re
from typing import Any, Dict, List, Optional, Tuple, TypedDict

from plone.app.textfield.value import RichTextValue

from interaktiv.translation.blocks import (
    BLOCK_HANDLERS,
    HTML,
    PLAIN,
    BlockHandler,
    DefaultBlockHandler,
    Finding,
    Pair,
    Path,
)


class Share(TypedDict):
    # used to keep track where values were translated -> needed for rebuilding
    block_id: str
    handler: Optional[BlockHandler]
    pairs: List[Pair]


BLOCKS_FIELD = "blocks"


class FieldExtractor:
    # fields that belong to translatable fields but are not translated themselves
    COMPANION_FIELDS: Tuple[str, ...] = ()

    def companions(self, field_id: str) -> Tuple[str, ...]:
        return self.COMPANION_FIELDS

    def localized(self, value: Any, target_language: str) -> Any:
        """The rebuilt value with what names its language set to the target language."""
        return value

    def handles(self, value: Any) -> bool:
        raise NotImplementedError

    def shares(self, value: Any) -> Optional[List[Share]]:
        return None

    def texts(self, value: Any, shares: Optional[List[Share]] = None) -> List[str]:
        raise NotImplementedError

    def rebuild(self, value: Any, translated: List[str], shares: Optional[List[Share]] = None) -> Any:
        raise NotImplementedError


class TextExtractor(FieldExtractor):
    def handles(self, value: Any) -> bool:
        return isinstance(value, str)

    def texts(self, value: str, shares: Optional[List[Share]] = None) -> List[str]:
        return [html.escape(value, quote=False)]

    def rebuild(self, value: str, translated: List[str], shares: Optional[List[Share]] = None) -> str:
        return html.unescape(translated[0])


class RichTextExtractor(FieldExtractor):
    def handles(self, value: Any) -> bool:
        return hasattr(value, "raw") and hasattr(value, "mimeType")

    def texts(self, value: Any, shares: Optional[List[Share]] = None) -> List[str]:
        return [value.raw or ""]

    def rebuild(self, value: Any, translated: List[str], shares: Optional[List[Share]] = None) -> Any:
        return RichTextValue(translated[0], mimeType=value.mimeType, outputMimeType=value.outputMimeType)


class TextListExtractor(FieldExtractor):
    """A collection of text lines, each value a text of its own; chosen by the field, not by the value."""

    COLLECTION_TYPES = (list, tuple, set, frozenset)

    def handles(self, value: Any) -> bool:
        return isinstance(value, self.COLLECTION_TYPES) and all(isinstance(item, str) for item in value)

    def texts(self, value: Any, shares: Optional[List[Share]] = None) -> List[str]:
        return [html.escape(item, quote=False) for item in value if item.strip()]

    def rebuild(self, value: Any, translated: List[str], shares: Optional[List[Share]] = None) -> Any:
        answers = iter(translated)
        items = [html.unescape(next(answers, item)) if item.strip() else item for item in value]

        # two words may share a translation: the first one stays
        return type(value)(dict.fromkeys(items))


class BlocksExtractor(FieldExtractor):
    COMPANION_FIELDS = ("blocks_layout",)

    def __init__(self, text_keys: Optional[List[str]] = None) -> None:
        self.default_handler = DefaultBlockHandler(text_keys)

    def handles(self, value: Any) -> bool:
        return isinstance(value, dict)

    def companions(self, field_id: str) -> Tuple[str, ...]:
        # another JSON field is read like blocks, but the layout belongs to the blocks alone
        return self.COMPANION_FIELDS if field_id == BLOCKS_FIELD else ()

    def _get_block_handler(self, block: Dict) -> BlockHandler:
        registered = BLOCK_HANDLERS.get(block.get("@type"))
        if registered is not None:
            return registered

        return self.default_handler

    def shares(self, value: Dict) -> List[Share]:
        shares = []

        for block_id, block in value.items():
            if isinstance(block, dict):
                handler = self._get_block_handler(block)
                pairs = handler.texts(block)
            else:
                handler = None
                wrapped_value = {block_id: block}
                pairs = self.default_handler.texts(wrapped_value)

            share = {
                "block_id": block_id,
                "handler": handler,
                "pairs": pairs,
            }
            shares.append(share)

        return shares

    def texts(self, value: Dict, shares: Optional[List[Share]] = None) -> List[str]:
        if shares is None:
            shares = self.shares(value)

        return [text for _share in shares for _path, text in _share["pairs"]]

    def rebuild(self, value: Dict, translated: List[str], shares: Optional[List[Share]] = None) -> Dict:
        if shares is None:
            shares = self.shares(value)

        blocks = {}
        consumed = 0
        for share in shares:
            block_id = share["block_id"]
            handler = share["handler"]
            pairs_count = len(share["pairs"])

            translated_share = translated[consumed : consumed + pairs_count]
            consumed += pairs_count

            if not translated_share:
                blocks[block_id] = copy.deepcopy(value[block_id])
            elif handler is None:
                wrapped_value = {block_id: value[block_id]}
                wrapped_rebuild = self.default_handler.rebuild(wrapped_value, translated_share)
                blocks[block_id] = wrapped_rebuild[block_id]
            else:
                blocks[block_id] = handler.rebuild(value[block_id], translated_share)

        return blocks


class JSONListExtractor(FieldExtractor):
    """A JSON field with a list on top: read like the content of one block."""

    def __init__(self, text_keys: Optional[List[str]] = None) -> None:
        self.handler = DefaultBlockHandler(text_keys)

    def handles(self, value: Any) -> bool:
        return isinstance(value, list)

    def texts(self, value: List, shares: Optional[List[Share]] = None) -> List[str]:
        return [text for _path, text in self.handler.texts(value)]

    def rebuild(self, value: List, translated: List[str], shares: Optional[List[Share]] = None) -> List:
        return self.handler.rebuild(value, translated)


JSON_LD_CONTEXT_KEY = "@context"
JSON_LD_TYPE_KEY = "@type"
JSON_LD_VOCABULARY = "schema.org"
JSON_LD_LANGUAGE_KEY = "inLanguage"
JSON_LD_NAME_KEY = "name"
# prose whatever the type of the object
JSON_LD_TEXT_KEYS = (
    "description",
    "headline",
    "title",
    "text",
    "about",
    "jobTitle",
    "yield",
    "measurementTechnique",
)
# lists of words, or the words in one string
JSON_LD_TEXT_LIST_KEYS = ("keywords", "mentions", "variableMeasured")
# the types whose name is a text; the name of any other type is taken for a proper name
JSON_LD_NAME_TYPES = (
    "Question",
    "HowTo",
    "HowToStep",
    "HowToSupply",
    "HowToTool",
    "WebPage",
    "Event",
    "Dataset",
    "ResearchProject",
    "Country",
)
MARKUP = re.compile(r"</?[a-zA-Z][^<>]*>")


def is_json_ld(node: Any) -> bool:
    if not isinstance(node, dict) or JSON_LD_TYPE_KEY not in node:
        return False

    context = node.get(JSON_LD_CONTEXT_KEY)
    contexts = context if isinstance(context, list) else [context]

    return any(isinstance(item, str) and JSON_LD_VOCABULARY in item for item in contexts)


class JSONLDExtractor(FieldExtractor):
    """Structured data of schema.org: what is prose is told by the key and the type, not by the site's keys."""

    def handles(self, value: Any) -> bool:
        if isinstance(value, list):
            return bool(value) and all(is_json_ld(item) for item in value)

        return is_json_ld(value)

    @staticmethod
    def _names_a_text(node: Dict) -> bool:
        types = node.get(JSON_LD_TYPE_KEY)
        types = types if isinstance(types, list) else [types]

        return all(item in JSON_LD_NAME_TYPES for item in types)

    @staticmethod
    def _finding(path: Path, text: str) -> Finding:
        return Finding(path, text, HTML if MARKUP.search(text) else PLAIN)

    def _walk(self, node: Any, path: Path = ()) -> List[Finding]:
        found: List[Finding] = []

        if isinstance(node, dict):
            for key, value in node.items():
                here = path + (key,)
                is_text = key in JSON_LD_TEXT_KEYS or key in JSON_LD_TEXT_LIST_KEYS
                if isinstance(value, str):
                    if not value.strip():
                        continue
                    if is_text or (key == JSON_LD_NAME_KEY and self._names_a_text(node)):
                        found.append(self._finding(here, value))
                elif isinstance(value, list) and key in JSON_LD_TEXT_LIST_KEYS:
                    for index, item in enumerate(value):
                        if isinstance(item, str) and item.strip():
                            found.append(self._finding(here + (index,), item))
                        else:
                            found.extend(self._walk(item, here + (index,)))
                else:
                    found.extend(self._walk(value, here))
        elif isinstance(node, list):
            for index, item in enumerate(node):
                found.extend(self._walk(item, path + (index,)))

        return found

    def texts(self, value: Any, shares: Optional[List[Share]] = None) -> List[str]:
        return [html.escape(text, quote=False) if kind == PLAIN else text for _path, text, kind in self._walk(value)]

    def rebuild(self, value: Any, translated: List[str], shares: Optional[List[Share]] = None) -> Any:
        result = copy.deepcopy(value)
        for (path, _text, kind), answer in zip(self._walk(value), translated):
            node = result
            for step in path[:-1]:
                node = node[step]
            node[path[-1]] = html.unescape(answer) if kind == PLAIN else answer

        return result

    def localized(self, value: Any, target_language: str) -> Any:
        if isinstance(value, dict):
            return {
                key: target_language
                if key == JSON_LD_LANGUAGE_KEY and isinstance(item, str)
                else self.localized(item, target_language)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self.localized(item, target_language) for item in value]

        return value


class ExtractorRegistry:
    def __init__(self, extractors: Optional[List[FieldExtractor]] = None) -> None:
        self._extractors = list(extractors or [])

    def register(self, extractor: FieldExtractor) -> None:
        self._extractors.insert(0, extractor)

    def for_value(self, value: Any) -> Optional[FieldExtractor]:
        for extractor in self._extractors:
            if extractor.handles(value):
                return extractor

        return None


def default_extractors(block_text_keys: Optional[List[str]] = None) -> ExtractorRegistry:
    return ExtractorRegistry(
        [
            # structured data comes first: it is a mapping or a list like the others
            JSONLDExtractor(),
            BlocksExtractor(block_text_keys),
            JSONListExtractor(block_text_keys),
            RichTextExtractor(),
            TextExtractor(),
        ]
    )

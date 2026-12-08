# Changelog

## Unreleased

- Added `GET @translation-fields` service to be used for type specific metadata selection
- Breaking: which fields go into a translation is decided per content type:
  title, description and page content always, the fields the metadata
  mapping has values for, and the fields chosen in `metadata_selection`;
  translated or taken over by the kind of field. Fields are read and written
  by their schema name (`subjects`, not `subject`), also in the metadata
  mapping and the report.
- Breaking: removed `translate_fields` and `copy_fields` from settings; the
  upgrade step to profile version 1001 removes the records.
- Added `excluded_fields` -> fields that are skipped
- Added `always_fields` -> fields that are always handled by translation
- Added `copied_fields` -> fields that are copied untranslated when handled
- Added vocabulary `interaktiv.translation.ContentTypes`
  for choice of not translated content types
- Fix: target language choice vocabulary when unknown value is stored
- Fixed do not show a stored API key in the browser
- Added service @translation-connection to test connection and retrieve account information
- The offered target languages come first in the translation service tab.
- Added encryption for API key based on cryptography.fernet
- Fix: saving the classic control panel no longer removes the API key; its
  password field shows no value, so an empty field keeps the stored key.
- DeepL glossary IDs per direction, from the site's default language to each
  offered target language (`glossary_ids`); the translation sends the
  direction's glossary along, and goes on without it when DeepL refuses it.
- Added service `POST @translation-glossaries`: the glossaries of the account
  (DeepL API v2), with the settings as the form holds them.
- References (`preview_image_link`, `relatedItems`, any relation field) can go
  along when chosen for the content type: each points at the translation of its
  target, else at the target itself, and the report lists them with the links.
- Link fields (`link_fields`, by default `remoteUrl` and `event_url`) are taken
  over, never sent to the service; an internal link points at the translation
  of its target where there is one. Before, the setting only acted on fields
  that were translated. The upgrade step to profile version 1001 adds the
  defaults to a site's own list and takes them out of `copied_fields`.
- Add handling for path criterion in query searches
- Machine translations of content without a workflow get the status
  `machine_without_review`.
- Breaking: an existing working copy is never overwritten, not even with
  `overwrite`; the translation is refused with 409.
- Breaking: `GET @translate` answers `languages` (with `machine` per
  language) instead of `target_languages`; on a multilingual site only site
  languages are offered.
- The machine translation marker and the `machine_translation` expander
  include `source_language`.
- Breaking: the metadata mapping (`metadata_mapping_table`) is a JSON field
  instead of CSV text: `{"field_id": [{"de": "…", "en": "…"}, …]}`, one
  object per value with one entry per language. An empty or missing language
  keeps the source value.
  The upgrade step to profile version 1001 converts an existing CSV mapping.
- Breaking: the source language setting (`default_source_language`) is gone;
  content without a language of its own is taken to be in the site's default
  language, so DeepL no longer detects the language. The upgrade step removes
  the record.
- The offered target languages are a choice of the site languages. The
  upgrade step keeps the codes the site has and drops the others.
- Breaking: `POST @translate` refuses a target language that is not offered
  for machine translation (409), for a preview as for a save, before the
  provider is called; the Classic form refuses it the same way. Before, only
  the front ends left such languages out.
- Fix: content without a language of its own no longer takes the language of
  a folder above as the source language for the provider; like the stored
  marker, it is taken to be in the site's default language.
- Breaking: content with an open working copy is not translated by machine
  (409), with or without `save`, before the provider is called: its live
  content would be translated, not the newer one in the working copy.
  `GET @translate` names that working copy as `working_copy_url`.
- The messages of refused or failed translations are translated (de, en):
  `POST @translate` answers its `message` in the language of the request,
  the Classic form shows it in the site's language. Alongside, a `code`
  (e.g. `source_working_copy`, `not_offered`, `translation_exists`, or the
  provider's own like `quota_exceeded`) and the `values` the message names
  (e.g. `{"language": "en"}`), for a front end to react to.
- Fix: an open working copy is found even after earlier working copies of
  the same content were deleted instead of discarded. plone.app.iterate
  takes the first relation it finds, a broken one left by such a deletion
  among them, and then answers no working copy; the translation looks for
  the intact relation itself.
- Breaking: on a multilingual site, content without a language of its own
  (e.g. outside the language root folders) is not translated (409,
  `code: no_language`), as plone.app.multilingual treats it as language
  independent. Before, its translations were made next to it, linked to
  nothing, and even into the site's default language.
- `GET @translate` answers `manual_translatable` (whether Plone's own form
  may translate the content by hand) and, when `translatable` is false, a
  `refusal` with its `code` and `message` in the language of the request.
- `GET @translation-fields` tells per field whether it may be added to the
  metadata mapping (`mappable`): a field of texts (text line, text, a choice
  of texts, or a collection of them) that goes along by its type; not one
  always translated, taken over by its name, the same in all languages, a
  reference or a link.
- The link report of `POST @translate` tells what an entry points at:
  `kind` is `image`, `file` or `link`. An image nothing else names is called
  by the alternative text of its block, else by its title.
- A new machine translation is named after its translated title, as one
  created by hand is (`/en/current-research`, not `/en/aktuelle-forschung`):
  the short name is chosen while plone.app.multilingual creates it, through
  an `ITranslationIdChooser` for `IDexterityTranslatable` that uses the
  folder's name chooser, with the title normalized by the rules of the
  target language; a taken name gets a number. Existing translations
  and working copies keep theirs; anything else plone.app.multilingual
  creates keeps its own way.
- Added `GET @translation-links`: the links of a content as it is now (blocks,
  link fields, references, path criteria), each with `text`, `kind`, `url`
  and a `status`, and a `summary` counting them by status. It changes nothing
  and asks no translation service. The status tells how a link stands to the
  language of the content: `translated` (the target is in that language),
  `translatable` (in another language, a translation exists; `translation`
  names it), `untranslated` (in another language, without a translation),
  `independent` (the target or the content has no language of its own),
  `broken` (the target is not found), `external` (leads out of the site; not
  checked any further). Needs the permission to edit the content.
- The entries of the link report of `POST @translate` carry the same
  `status`; a link just pointed at the translation of its target is
  `translated`. Links out of the site stay out of that report.
- Fix: a translated text block keeps what its HTML has no place for: the
  style of a paragraph or list (`styleName`), the style of a word
  (`style-…` on a text node), and the data of a link beside its url
  (`target`, `title`). Such a node is numbered (`data-slate-node`), only the
  number travels to the translation service, and the properties are given
  back by it, also where the translation moved or split the text.
- The fields per content type name how each field goes along:
  `metadata_selection` is `{portal_type: {field_id: "translate" | "copy"}}`
  now, no longer a list of fields. A text may be translated or taken over; a
  number, a date, a file, a choice, a list, a reference, a link, a language
  independent field and a field named in `copied_fields` are only taken
  over. What always goes along, and a field the mapping has values for, has
  no choice. `GET @translation-fields` tells the modes a field can take
  (`modes`). Upgrade step 1001 → 1002 turns the lists into the new form,
  each field with the mode it had by its kind; a list still found is read
  that way too. Needs the front end that writes the new form.
- Fix: a listing that searches below a navigation path or a relative path
  is pointed at the translation of its folder, as one with an absolute path
  already was. A folder without a translation is kept and reported.
- Fix: the text of an HTML block is translated. It goes to the provider as
  HTML, like a rich text, so tags and attributes stay; before, the block
  was left in the source language.
- Fix: a link in an HTML block is pointed at the translation of its target
  and shows in the report and in the link status. A path stays a path and a
  full address of the site a full address; a view, the query and the anchor
  are kept.
- Fix: an image in an HTML block (`src` of `<img>`) is pointed at the
  translation of the image and reported as an image. A named scale is kept;
  the address of a computed scale, as copied from the browser, becomes that
  of the image as it was uploaded.
- Fix: a `resolveuid` link in an HTML block gets the UID of the translation
  of its target; the report names it by the addresses of both pages.
- Fix: the links and images in the rich text of a block are pointed at
  translations the same way. A rich text is what the text keys of the
  settings name and what holds its HTML under `data`.
- Fix: what an object browser stored of its target (`Title`, `UID`,
  `getURL`, …) is told anew of the translation the link is pointed at, as
  if the target were chosen again; before, only `@id` changed and the rest
  kept describing the page of the source language. The entry keeps its
  keys; what the translation does not tell has no value. An entry whose
  target has no translation stays as it is.
- Fix: what an object browser stored of its target is no longer sent to
  the provider. Its `title` and `description` were machine translated and
  then differed from `Title` and `Description` of the same entry, and from
  the page the link leads to.
- On a multilingual site, content of a type without the behavior of
  plone.app.multilingual (`plone.translatable`) is not translated (409,
  `code: not_translatable`), before the provider is called; `GET @translate`
  answers `translatable` and `manual_translatable` false with the `refusal`.
  Before, the provider was asked and paid, and only then plone.app.multilingual
  failed to create the translation.
- JSON fields can be chosen per content type in `metadata_selection`:
  translated like the page content (prose keys translated, internal links
  pointed at the translation of their target) or taken over unchanged. A JSON
  field with a list on top is read too. Nothing is chosen by default; `Dict`
  and `Object` fields stay impossible.
- A list of text lines (keywords, search words) can be chosen to be translated
  per content type in `metadata_selection`: every value is translated on its
  own, values that share a translation are kept once. Such a field is still
  taken over by default, and the metadata mapping comes first where it has
  values for the field.
- Structured data of schema.org (JSON-LD) in a JSON field chosen to be
  translated is read by rules of its own instead of the prose keys of blocks:
  descriptive keys are translated, `name` only where the `@type` names a text
  (a question, a how-to, a page, an event) and not a person or organization,
  lists of keywords value by value, marked-up text as HTML, and `inLanguage`
  is set to the target language.
- Added `target_variants`: which variant of a language DeepL translates into
  (British or American English). The choice is what DeepL names as target
  languages for the stored key; a variant counts for every site language of
  its language. Without a choice the code of the site language is sent as
  before. The upgrade step to profile version 1003 adds the record.
- The target languages of DeepL are asked with `GET /languages?type=target`.
- Added `style_ids`: a DeepL style rule list per target language; the
  translation sends the list of the target language along (`style_id`), with
  the glossary of the direction where there is one. What DeepL refuses is left
  out one by one, the style rules first, and the translation goes on.
- Added service `POST @translation-style-rules`: the style rule lists of the
  account (DeepL API v3), with the settings as the form holds them.
- The upgrade step to profile version 1004 adds the record of `style_ids`.
- Added `style_profile_id`: a DeepL style profile for the site. With one, the
  translation sends the profile (`style_profile_id`) in place of the glossary
  and style rule IDs; a profile DeepL refuses is left out and the translation
  goes on without customizations.
- Added service `POST @translation-style-profiles`: the style profiles of the
  account (DeepL API v3), with the number of glossaries, style rule lists and
  translation memories each bundles.
- The upgrade step to profile version 1005 adds the record of
  `style_profile_id`.
- Added `translation_context`: a text of the site that describes it and is
  sent along with every DeepL translation (`context`), with a style profile
  or with glossary and style rules. It is the first that is left out when
  DeepL refuses a request. The upgrade step to profile version 1006 adds the
  record.
- The control panel names a widget for `target_languages` and
  `target_variants` (`translation_choices`): the front end shows its choice
  of several without the focus of the form. In a project whose form gives the
  first field of a tab the focus on every rendering, the choice took the
  focus from the field typed into.
- Fix: the control panel could not be saved with an emptied
  `style_profile_id` or `translation_context` ("Object is of wrong type"):
  the front end stores an emptied text field as null, and both fields took
  only an empty text for no value. The upgrade step to profile version 1007
  renews their records; what is stored is kept.
- Added `translation_memory_ids`: a DeepL translation memory per direction
  from the default language; the translation sends it along
  (`translation_memory_id`) with glossary, style rules and context, and
  leaves it out when DeepL refuses it. A style profile takes its place as it
  does for the other single IDs. The matching threshold is left to DeepL.
- Added service `POST @translation-memories`: the translation memories of the
  account (DeepL API v3) with their languages and number of segments.
- The upgrade step to profile version 1008 adds the record of
  `translation_memory_ids`.

## 1.0.0a1 (2026-10-14)

- Initial public release.

# Web research

The ordinary chat planner favors web verification for questions involving facts, named products, current information, comparisons and software. Greetings, original writing, self-contained calculations and transformations of user-provided material can stay local. An explicit request to skip the web takes precedence. The Deep Research button selects a longer investigation with planning and report review.

## Configure providers

Use a private SearXNG installation with its JSON response format enabled. Start from the [sample](../search/defaults.example.yml) or a compatible configuration with a `keep_only` list. Generate the settings in a protected directory with a fresh server secret. Use a separate environment with PyYAML for the setup script.

```sh
umask 077
python -m pip install PyYAML
python search/configure_indices.py search/defaults.example.yml /tmp/chatness.new.yml --port 8888
# Replace the placeholder secret privately before installing the settings.
```

Set `CHAT_SEARXNG_URL=http://127.0.0.1:8888/search` on the web gateway. Verify the configured engine list against the installed SearXNG version. Only a loopback HTTP endpoint with the `/search` path is accepted. An empty environment value disables lookup. The server sends public keywords to upstream search engines. Do not send private identifiers or file contents in search requests.

The reference configuration enables five general engines and retains two optional science indexes. Ten further providers are queried on demand through the `images`, `news`, `papers`, `biomed`, `code` and `texts` collections. A provider may rate-limit requests, change its interface or return no hits. Scope restrictions take precedence. An image hit points to a source page and does not establish a license or attribution.

## Effort and bounded decisions

| UI level | Model value | Ordinary research | Deep Research | Searches | Reads | Tool decisions |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| None | none | 15 s | 28 s | 6 / 7 | 6 / 8 | 2 / 3 |
| Low | low | 24 s | 42 s | 7 / 9 | 8 / 12 | 3 / 5 |
| Medium | medium | 38 s | 65 s | 9 / 12 | 11 / 17 | 5 / 8 |
| High | xhigh | 55 s | 95 s | 12 / 16 | 15 / 24 | 8 / 12 |

Paired limits are ordinary / deep. Time covers research and its internal decisions. Queueing, answering, report verification and workspace execution can extend the overall latency. The agent can conclude earlier. Set `CHAT_EFFORT_PROFILES` only for model profiles that accept this mapping. The authoritative limits live in `studio_budget.py`.

## Reading and verification

The reader validates public destinations and bounded responses, extracts HTML and PDF text and can use Playwright inside a disposable guest. The browser supports a limited set of local page interactions and screenshots. It has no personal browser session. A denied page is reported as unavailable. A result snippet is weaker evidence than a passage retrieved from a page.

### Product sources

When a comparison requests manufacturers or official sources, the known brand registry limits which publishers can contribute evidence. A regional site with an unconfirmed affiliation and a distributor PDF can help discovery without qualifying as primary evidence. An explicit site constraint still applies. Unknown brands need independent confirmation. An explicit manufacturer-only request can trigger a request for the official domain. When a user asks for EU registry evidence only, the product flow ends on the verified sheets without adding a general manufacturer search.

For European energy labels, ChatNess tries an international SearXNG query and, when needed, the Covala directory as a discovery lead. Only the public model identifier is used in those lookups. A label number is a lead. The reader obtains the product group from the official EPREL QR response when necessary, constructs a new URL on the registry's fixed HTTPS host and opens the product sheet. It checks the exact model and known brand against the PDF before citing that sheet. The QR step does not follow arbitrary redirects. Lookups and reads share the same turn budget. This integration uses public web documents and requires no API key. It does not call the restricted public database API.

The verifier checks citation identifiers, evidence at cell level and documented arithmetic conversions. It may omit unsupported claims. Review important conclusions against the linked passages. Search and verification cannot guarantee that every source is accurate or that every provider was reachable.

### Comparisons from measured fields

For a narrow comparison, the reader can offer a table of measurements taken from multiple primary documents. Each requested model must match its own opened document. The reader keeps the original value, unit, source number and a short verbatim span. It handles common dimensions and per-cycle water or energy consumption in English and Italian. A repeated page heading can separate fragments of one row. Missing passages and page breaks prevent the reader from joining unrelated fragments.

The model receives the question and column labels. It can select rows by product, rows by measurement or a full written answer. The server builds each cell from the corresponding source and checks the citations before display. Conflicting figures, missing columns, incompatible units and requests for calculations retain the usual research and review path. The reader does not attempt to reconstruct arbitrary PDF layouts or infer missing values.

[Valkey setup](../search/cache/README.md) documents the optional, short-lived shared cache for eligible public pages. The optional local relevance service in `search/rank.py` expects a separately verified multilingual E5 model, its manifest, PyTorch, Transformers and the configured Unix peer names. Set `CHAT_RANK_MODEL` and `CHAT_RANK_ALLOWED_USERS`. Review its hard-coded manifest check before changing the model. The lexical path remains usable without the service.

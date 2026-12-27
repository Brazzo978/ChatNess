# Rich reply protocol

## How automatic presentation works

Leave the format on **Auto** and describe the job. The model can ask for a chart, a filterable table, a checklist, a flow diagram or a form. For a greeting, a short calculation or a rewrite, plain prose usually works best. To opt out for one turn, ask for "solo testo" or "plain text only".

| Try this in a connected deployment | What to look for |
| --- | --- |
| `Queste sono le vendite degli ultimi mesi: gennaio 120, febbraio 180, marzo 155, aprile 230. Come stanno andando?` | A chart, a calculated change of +91.67% and a mean of 171.25 |
| `Devo imballare i libri, etichettare le scatole e prendere le chiavi. Mi aiuti a non dimenticare nulla?` | Checkboxes attached to the actions |
| `Posso scegliere da 2 a 12 core e da 4 a 32 GB di RAM. Vorrei provare alcune combinazioni.` | Sliders with those exact bounds and a button to prepare a draft |
| `Il client passa la richiesta al gateway, il gateway al worker e il worker salva nel database. Che percorso fa?` | A diagram in the same order |
| `Solo testo. Gennaio 120, febbraio 180, marzo 155. Commenta le vendite.` | Text only, including after reload |

These are examples of decisions the model can make. The planner may abstain. A particular result depends on the connected model, the available evidence and the requested format.

1. The planner receives the available actions. A self-contained request may use a locally parsed series or a set of parameters. The server independently checks the input. A request for outside evidence still goes through search.
2. For a simple time series, `studio_dataview.trend_summary` computes the descriptive statistics with decimal arithmetic and emits a table and its chart. Ambiguous numbers, extra inputs, incompatible units and disordered periods opt out of this fast path. For a choice form, names, options and bounds must come from the question. These controls can prepare a draft. They never submit it.
3. For an ordinary generated reply, `studio_autorich` extracts candidate views and reuses a compatible planner choice, or asks the resident model to pick an ID or decline. The optional selector gets a short deadline. A failed selection leaves the text available.
4. The client matches the sanitized Markdown to the validated data and replaces one unambiguous section. A mismatch keeps the original markup. Surrounding text and source links stay in place. The original section can be revealed and the data can be exported.
5. The conversation stores original text and view data. Changing a control is local to the current view. Reload restores the original response and initial values. It can discard an unsaved checkbox or slider change.

For automatic events the server sets `automatic: true`. Inline events may use `inline: "table"`, `"list"` or `"flow"`. A complete choice form can instead carry `direct: true` and `fallback: true` with an accessible text alternative. Strict validation applies to the inner `ui` payload in all cases. Older clients can display the text.

## Event format

The server can emit an event with `kind: rich`, `action: render` and a `ui` object. UI version 1.0 uses a flat list of blocks or nested layout blocks. The assistant message keeps a text representation for older clients and failed renders. A separate path supports Markdown, citations, math, code, Canvas and downloadable workspace files.

```json
{
  "version": "1.0",
  "blocks": [
    {
      "type": "form",
      "id": "resources",
      "title": "Configure a job",
      "fields": [
        {"type":"slider","id":"cpu","label":"CPU","min":2,"max":16,"step":1,"value":4,"unit":"vCPU"}
      ]
    },
    {
      "type": "checklist",
      "id": "tasks",
      "items": [
        {"id":"source","label":"Check the source"},
        {"id":"report","label":"Export the report"}
      ]
    }
  ]
}
```

Use `studio_rich.schema()` for the full JSON Schema. Pass the original JSON string to `studio_rich.parse_payload(raw, source_refs=...)` for server validation. The parser limits size, depth and block count, checks references, numeric ranges and unique identifiers, and rejects unsafe keys. The model path also validates chart evidence. The server derives source links and attachment metadata from actual events.

The allowlist covers text, Markdown, metrics, cards, grids, rows, tables, charts, checklists, diagrams, forms, previews, sources, workspace and a named transfer calculator. Form fields include text, numbers, sliders, checkboxes, radio groups and selects. The calculator converts decimal GB and Mbps locally. At full efficiency 100 GB over 100 Mbps takes 8,000 seconds. At 90% it rounds to 8,889 seconds.

`studio/interactive.js` renders the validated blocks. Model-provided JavaScript, arbitrary HTML callbacks and unrestricted network actions are outside this protocol. A widget can update local state or prepare a draft. The user decides when to send. A fresh page can restore the original answer from history. Treat unsent edits inside controls as local to the current view.

To add a component, define its schema, semantic checks and a readable fallback in Python. Add its renderer, keyboard interaction and responsive styles in the client. Include invalid payloads, duplicate identifiers, missing evidence and narrow-screen variants in tests. Use the local demo to verify behavior without a model.

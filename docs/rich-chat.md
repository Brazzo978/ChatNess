# Rich reply protocol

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

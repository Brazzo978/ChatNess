# Connecting a real installation

The full application integrates with a compatible Strata Router. A standalone OpenAI-compatible inference URL is insufficient for the current identity and scheduling contract. Start with `demo.py` for a local UI review.

## Service boundaries

1. `gateway:web` serves `/chat/` and `/chat-api/`. It checks the Router session, provisions the managed key via the internal service, persists turns and streams events. The Studio client owns the interface. Some legacy routes can still proxy to an existing Open WebUI installation.
2. `gateway:model` is a separate internal ASGI application. It verifies the gateway identity, holds encrypted per-user Router credentials and forwards resident-model requests. Bind this application only to a protected loopback address. Do not expose the provision endpoint.
3. Router provides session identity, profile and slot status, managed-key provisioning, streaming completions and optional transcription. See `gateway.py`, `managed_keys.py` and `integration/test_router_sso_integration.py` for the specific contract. Supply the matching router source and dependencies under `integration/router-stage/` for the integration test.
4. Optional services include [SearXNG, ranking and Valkey](research.md) and a [KVM workspace supervisor](../workspace/README.md). Place public ingress behind a TLS proxy with response buffering disabled for streaming and an upload allowance sufficient for a 20 MiB clip plus multipart framing.

## Configuration

Configure the ASGI processes with a service manager. Keep service secrets in protected credentials, outside version control. The default development ports on loopback are 8090 for Router, 8097 for web, 8098 for the legacy UI and 8099 for the model gateway. Start separate Uvicorn processes for `gateway:web` and `gateway:model` with one worker each. Keep using the same stable identity and encryption keys through upgrades.

| Setting | Purpose |
| --- | --- |
| `CHAT_ROUTER_URL`, `CHAT_MODEL_URL`, `CHAT_WEB_URL` | Router, internal model service and legacy UI base URLs |
| `CHAT_PUBLIC_URL`, `CHAT_LOGIN_URL` | Expected LAN web origin and Router login page |
| `STUDIO_DB` | Absolute protected writable path for the conversation database. Use the same database for the LAN and public web services on one server. |
| `CHAT_PROVISION_SECRET`, `CHAT_CONNECTION_KEY`, `CHAT_IDENTITY_SECRET` | Separate high-entropy secrets shared only by the two gateway services |
| `STATE_DIRECTORY`, `CREDENTIALS_DIRECTORY` | Model service state and credentials. Provide `managed-key-encryption` for the encrypted key store, and the Router integration credentials required by `gateway.py`. |
| `CHAT_WEB_ORIGIN`, `CHAT_ROUTER_ORIGIN`, `CHAT_EDGE_PEER`, `CHAT_EDGE_SECRET` | Public SSO integration. Supply all four only behind a compatible trusted edge that overwrites inbound identity headers. |
| `CHAT_EFFORT_PROFILES`, `CHAT_VISION_PROFILES` | Comma-separated profile IDs that actually support these features |
| `STUDIO_PROTECTED_HOSTS` | Space-separated protected host suffixes for your own domains |
| `STUDIO_WORKSPACE_SOCKET` | VM supervisor socket. Set to an empty string to disable. |
| `CHAT_SEARXNG_URL`, `STRATA_WEBCACHE_SOCKET` | Loopback JSON search URL and optional local HTML cache |

## Reconnection, privacy and retention

For requests with a `style` field, the NDJSON stream begins with an `accepted` record containing the request ID after the turn has been saved. A successful HTTP response acknowledges the request. Read through the terminal `done` record and check `status`. A `plain: true` flag suppresses automatic visuals on the completed turn and in history. Unknown event types should be ignored. Clients without the `style` field keep the original sequence.

The first stream belongs to a server-side job. A disconnected browser can reconnect to the active chat. Explicit Stop requests cancellation. Shutdown, process loss, an upstream interruption or a reboot can end the turn. Drain active turns before rolling out a new version. History can contain user text, attachments, evidence, optional context and media contact sheets. Restrict its location, backups and logs. Workspace file expiration applies separately from conversation retention.

Optional personal context belongs to a signed-in user and is editable or removable. The application stores schedules as in-app reminders. A due prompt remains a draft until the user sends it. The model cannot create external schedules or impersonate the user.

## Staging checks before deployment

- Test regular and admin accounts, expired sessions, direct links and cross-account denial. Check that managed keys never appear in page data, logs or downloads.
- Use the intended model for an ordinary streaming reply. Stop mid-stream, reload, open history, then submit another turn.
- Close a tab during an Excel job and reopen it. Verify the workbook's cells, chart and formula. Confirm another account cannot list or download it.
- Try a real named product, an unknown identifier, a two-publisher research request, a blocked page, a bad document and a short video with known scenes.
- Test both narrow and desktop viewports. Look for overflow, stuck controls, duplicated messages, stale links, browser errors and unexpected network activity.
- Back up code, configuration and databases before upgrading. Keep the old image, verify a reverse patch in staging and leave unrelated services untouched.

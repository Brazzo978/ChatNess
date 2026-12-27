"""Exercise saved context and in-app reminder scheduling with synthetic owners and clocks."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import FastAPI
import httpx
from starlette.requests import Request

import studio_api as studio
from studio_documents import library
import studio_personal as personal


def _time(value):
    return datetime.fromisoformat(value).timestamp()


class Fixture:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = studio.Store(Path(tmp.name) / "chat.sqlite")
        personal.initialize(self.store)
        self.current = _time("2030-01-01T10:00:00Z")

    def clock(self):
        return self.current

    def automation(self, method="GET", ident=None, data=None, *, owner=1, dismiss=False):
        return personal.automations(self.store, owner, method, ident, data,
                                    dismiss=dismiss, clock=self.clock)

    def create(self, **fields):
        return self.automation("POST", data={
            "kind": "reminder", "text": "Invia il riepilogo",
            "scheduled_at": "2030-01-01T12:00", "timezone": "UTC", "recurrence": "none",
            **fields,
        })

    def context(self, method="GET", data=None, *, owner=1):
        return personal.personal_context(self.store, owner, method, data)

    def dismiss(self, item, occurrence):
        return self.automation("POST", item["id"], {"occurrence_at": occurrence}, dismiss=True)

    def assert_failure(self, status, call, *args, **kwargs):
        with self.assertRaises(studio.Failure) as failure:
            call(*args, **kwargs)
        self.assertEqual(failure.exception.status, status)


class PersonalTests(Fixture, unittest.TestCase):
    def test_context_requires_opt_in_and_is_deletable_and_isolated(self):
        defaults = {"enabled": False, "text": "", "updated_at": None}
        self.assertEqual(self.context(), defaults)
        saved = self.context("PUT", {"enabled": False, "text": "Preferisco risposte concise."})
        self.assertEqual(saved["text"], "Preferisco risposte concise.")
        self.assertEqual(personal.personal_instruction(self.store, 1), "")
        self.context("PUT", {"enabled": True, "text": saved["text"]})
        self.assertEqual(personal.personal_instruction(self.store, 1), saved["text"])
        self.assertEqual(personal.personal_instruction(self.store, 2), "")
        self.assertEqual(self.context(owner=2), defaults)
        self.assertEqual(library(self.store, 1, "preferisco")["matches"], [])
        self.assertEqual(self.context("DELETE", owner=2), defaults)
        self.assertTrue(self.context()["enabled"])
        self.assertEqual(self.context("DELETE"), defaults)
        self.assertEqual(personal.personal_instruction(self.store, 1), "")
        self.assertEqual(self.context(), defaults)

    def test_context_rejects_invalid_values_without_overwriting_saved_context(self):
        expected = self.context("PUT", {"enabled": True, "text": "Contesto\nmultilinea"})
        self.assertEqual(self.context("PUT", {"enabled": True, "text": expected["text"]}), expected)
        for data in ({"enabled": 1, "text": "A"}, {"enabled": True},
                     {"owner": 2, "enabled": True, "text": "A"},
                     {"enabled": True, "text": "A" * (personal.MAX_TEXT + 1)},
                     {"enabled": True, "text": "\x1fA"}, {"enabled": True, "text": "\ud800"}):
            with self.subTest(data=data):
                self.assert_failure(400, self.context, "PUT", data)
        self.assertEqual(self.context(), expected)

    def test_reminder_survives_reopen_until_dismissed_and_dismiss_is_idempotent(self):
        reminder = self.create()
        self.assertEqual(reminder["next_at"], "2030-01-01T12:00:00Z")
        self.assertEqual(self.automation()["due"], [])
        self.current = _time("2030-01-05T00:00:00Z")
        self.store = studio.Store(self.store.path)
        personal.initialize(self.store)
        first = self.automation()["due"]
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["occurrence_at_local"], "2030-01-01T12:00")
        self.assertEqual(self.automation()["due"], first)
        closed = self.dismiss(reminder, first[0]["occurrence_at"])
        self.assertIsNone(closed["next_at"])
        self.assertEqual(self.dismiss(reminder, first[0]["occurrence_at"]), closed)
        self.assertEqual(self.automation()["due"], [])
        self.assertEqual(self.automation("DELETE", reminder["id"]), {"ok": True})
        self.assertEqual(self.automation(), {"automations": [], "due": []})

    def test_prompt_is_just_a_due_record_and_operations_are_owner_scoped(self):
        prompt = self.create(kind="prompt", text="Scrivi un riepilogo")
        self.current = _time("2030-01-01T12:00:00Z")
        self.assertEqual(self.automation()["due"][0]["text"], "Scrivi un riepilogo")
        self.assertEqual(self.automation(owner=2), {"automations": [], "due": []})
        for method, data, dismiss in (
            ("PATCH", {"paused": True}, False), ("DELETE", None, False),
            ("POST", {"occurrence_at": prompt["next_at"]}, True),
        ):
            self.assert_failure(404, self.automation, method, prompt["id"], data, owner=2, dismiss=dismiss)
        with self.store.connect() as db:
            for table in ("chats", "turns", "prompts", "assistant_leases"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
        self.assertEqual(self.automation()["due"][0]["kind"], "prompt")

    def test_offline_recurring_catch_up_and_stale_dismiss_keep_the_newest_alert(self):
        daily = self.create(recurrence="daily")
        self.current = _time("2030-01-01T12:00:00Z")
        old = self.automation()["due"][0]
        self.current = _time("2030-01-11T13:00:00Z")
        self.assert_failure(409, self.dismiss, daily, old["occurrence_at"])
        latest = self.automation()["due"]
        self.assertEqual([item["occurrence_at"] for item in latest], ["2030-01-11T12:00:00Z"])
        self.assertEqual(self.dismiss(daily, latest[0]["occurrence_at"])["next_at"], "2030-01-12T12:00:00Z")
        self.current = _time("2030-01-12T12:00:00Z")
        self.dismiss(daily, latest[0]["occurrence_at"])
        self.assertEqual(self.automation()["due"][0]["occurrence_at"], "2030-01-12T12:00:00Z")

    def test_paused_recurring_skips_backlog_and_allows_text_updates(self):
        weekly = self.create(recurrence="weekly")
        self.automation("PATCH", weekly["id"], {"paused": True})
        self.current = _time("2030-01-18T10:00:00Z")
        self.assertEqual(self.automation()["due"], [])
        edited = self.automation("PATCH", weekly["id"], {"text": "Nuovo testo"})
        self.assertTrue(edited["paused"])
        self.assertEqual(edited["text"], "Nuovo testo")
        active = self.automation("PATCH", weekly["id"], {"paused": False})
        self.assertFalse(active["paused"])
        self.assertEqual(active["next_at"], "2030-01-22T12:00:00Z")
        self.assertEqual(self.automation()["due"], [])

    def test_one_time_pause_preserves_unread_reminder_and_schedule_can_be_replaced(self):
        item = self.create()
        self.automation("PATCH", item["id"], {"paused": True})
        self.current = _time("2030-01-03T10:00:00Z")
        self.assertEqual(self.automation()["due"], [])
        self.automation("PATCH", item["id"], {"paused": False})
        self.assertEqual(self.automation()["due"][0]["occurrence_at"], item["next_at"])
        self.automation("PATCH", item["id"], {"scheduled_at": "2030-01-04T10:00"})
        self.assert_failure(409, self.dismiss, item, item["next_at"])
        self.assertEqual(self.automation()["due"], [])

    def test_strict_content_kind_date_zone_recurrence_and_status(self):
        for fields in ({"owner": 9}, {"kind": "external"}, {"kind": {}}, {"text": "  "},
                       {"text": "A" * (personal.MAX_TEXT + 1)}, {"text": "A\u0000B"},
                       {"scheduled_at": "2030-01-01T09:00"}, {"scheduled_at": "2030-02-31T12:00"},
                       {"scheduled_at": "2030-02-01T12:00Z"}, {"timezone": "../Europe/Rome"},
                       {"timezone": "not/a/timezone"}, {"recurrence": "hourly"}, {"paused": True}):
            with self.subTest(fields=fields):
                self.assert_failure(400, self.create, **fields)
        item = self.create()
        self.assert_failure(400, self.automation, "PATCH", item["id"], {"paused": 1})
        self.assert_failure(400, self.automation, "PATCH", item["id"], {})
        self.assert_failure(400, self.dismiss, item, "2030-01-01T12:00:00+00:00")

    def test_cap_is_per_owner_and_serialized_across_concurrent_writes(self):
        self.create()
        with patch.object(personal, "MAX_AUTOMATIONS", 2):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(self.create) for _ in range(2)]
                outcomes = [future.exception() for future in futures]
            failures = [outcome for outcome in outcomes if outcome is not None]
            self.assertEqual(len(failures), 1)
            self.assertIsInstance(failures[0], studio.Failure)
            self.assertEqual(failures[0].status, 409)
            self.assertEqual(len(self.automation()["automations"]), 2)
            self.automation("POST", owner=2, data={
                "kind": "reminder", "text": "Altro account", "scheduled_at": "2030-01-01T17:00",
                "timezone": "UTC", "recurrence": "none",
            })
            self.assertEqual(len(self.automation(owner=2)["automations"]), 1)


class TimezoneTests(Fixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            ZoneInfo("Europe/Rome")
        except ZoneInfoNotFoundError:
            self.skipTest("Serve il database IANA di sistema o il pacchetto Python tzdata.")

    def test_weekly_preserves_wall_clock_crossing_summer_time(self):
        item = self.create(scheduled_at="2030-03-24T10:00", timezone="Europe/Rome", recurrence="weekly")
        self.assertEqual(item["next_at"], "2030-03-24T09:00:00Z")
        self.current = _time("2030-03-31T09:00:00Z")
        self.assertEqual(self.automation()["due"][0]["occurrence_at_local"], "2030-03-31T10:00")
        advanced = self.dismiss(item, "2030-03-31T08:00:00Z")
        self.assertEqual(advanced["next_at"], "2030-04-07T08:00:00Z")

    def test_gap_shifts_a_recurring_occurrence_and_rejects_direct_schedule(self):
        self.assert_failure(400, self.create, scheduled_at="2030-03-31T02:30", timezone="Europe/Rome")
        item = self.create(scheduled_at="2030-03-30T02:30", timezone="Europe/Rome", recurrence="daily")
        self.current = _time("2030-03-31T01:30:00Z")
        due = self.automation()["due"][0]
        self.assertEqual(due["occurrence_at_local"], "2030-03-31T03:30")
        result = self.dismiss(item, due["occurrence_at"])
        self.assertEqual(result["next_at"], "2030-04-01T00:30:00Z")

    def test_ambiguous_time_uses_first_occurrence_once(self):
        item = self.create(scheduled_at="2030-10-27T02:30", timezone="Europe/Rome", recurrence="weekly")
        self.assertEqual(item["next_at"], "2030-10-27T00:30:00Z")
        self.current = _time("2030-10-27T01:30:00Z")
        due = self.automation()["due"]
        self.assertEqual([row["occurrence_at"] for row in due], ["2030-10-27T00:30:00Z"])
        self.assertEqual(self.dismiss(item, due[0]["occurrence_at"])["next_at"], "2030-11-03T01:30:00Z")


class DispatchTests(Fixture, unittest.IsolatedAsyncioTestCase):
    async def dispatch(self, path, method, data=None, *, owner=1):
        async def receive():
            return {"type": "http.request", "body": json.dumps(data).encode(), "more_body": False}

        request = Request({"type": "http", "method": method}, receive)
        with patch.object(studio, "storage", return_value=self.store):
            return await personal.dispatch(None, request, path, {"user_id": owner}, None)

    async def test_dispatch_uses_authenticated_owner_and_rejects_other_routes_and_methods(self):
        self.assertTrue(personal.matches("automations/invalid"))
        self.assertFalse(personal.matches("automations-settings"))
        saved = await self.dispatch("personal-context", "PUT", {"enabled": True, "text": "Prova"})
        self.assertEqual(saved["text"], "Prova")
        self.assertEqual((await self.dispatch("personal-context", "GET", owner=2))["text"], "")
        self.assertEqual((await self.dispatch("personal-context", "DELETE"))["text"], "")
        for path, method, status in (
            ("context", "GET", 404), ("automations/invalid", "GET", 404),
            ("automations", "PUT", 405), ("automations/" + "a" * 32 + "/dismiss", "GET", 405),
        ):
            with self.subTest(path=path, method=method), self.assertRaises(studio.Failure) as failure:
                await self.dispatch(path, method)
            self.assertEqual(failure.exception.status, status)
        unicode_text = "🪁" * personal.MAX_TEXT
        accepted = await self.dispatch("personal-context", "PUT", {"enabled": True, "text": unicode_text})
        self.assertEqual(accepted["text"], unicode_text)
        with self.assertRaises(studio.Failure) as failure:
            await self.dispatch("personal-context", "PUT", {"enabled": True, "text": "A" * 40000})
        self.assertEqual(failure.exception.status, 413)

    async def test_real_asgi_routes_require_session_and_protect_account_resources(self):
        async def router_user(cookie):
            owner = {"fake-session-1": 1, "fake-session-2": 2}.get(cookie)
            return {"user_id": owner} if owner else None

        app = FastAPI()
        studio.install(app, SimpleNamespace(PUBLIC_LOGIN=None, PUBLIC="http://test",
                                            router_user=router_user))
        store_path = self.store.path.with_name("fresh-api.sqlite")
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with (patch.dict(os.environ, STUDIO_DB=str(store_path)),
                  patch.object(personal, "time", SimpleNamespace(time=self.clock))):
                context_url = "/chat-api/personal-context"
                automation_url = "/chat-api/automations"
                owner = {"cookie": "strata_session=fake-session-1", "x-strata-chat": "1"}
                other = {"cookie": "strata_session=fake-session-2", "x-strata-chat": "1"}
                self.assertEqual((await client.get(context_url)).status_code, 401)
                self.assertEqual((await client.put(
                    context_url, headers={"cookie": owner["cookie"]}, json={"enabled": True, "text": "A"}
                )).status_code, 403)
                saved = await client.put(context_url, headers=owner, json={"enabled": True, "text": "A"})
                self.assertEqual(saved.status_code, 200)
                self.assertEqual(saved.headers["cache-control"], "private, no-store")
                self.assertEqual((await client.get(context_url, headers=other)).json()["text"], "")
                created = await client.post(automation_url, headers=owner, json={
                    "kind": "prompt", "text": "Prepara il riepilogo", "recurrence": "none",
                    "scheduled_at": "2030-01-01T12:00", "timezone": "UTC",
                })
                self.assertEqual(created.status_code, 200)
                item_url = f"{automation_url}/{created.json()['id']}"
                self.current = _time("2030-01-01T12:00:00Z")
                due = (await client.get(automation_url, headers=owner)).json()["due"]
                self.assertEqual(len(due), 1)
                self.assertEqual((await client.delete(item_url, headers=other)).status_code, 404)
                payload = {"occurrence_at": due[0]["occurrence_at"]}
                self.assertEqual((await client.post(item_url + "/dismiss", headers=other, json=payload))
                                 .status_code, 404)
                self.assertEqual((await client.post(item_url + "/dismiss", headers=owner, json=payload))
                                 .status_code, 200)
                self.assertEqual((await client.get(automation_url, headers=owner)).json()["due"], [])


if __name__ == "__main__":
    unittest.main()

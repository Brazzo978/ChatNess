import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

import studio_api as api
import studio_browser as browser
from test_studio_rich import Job


def request(text):
    job = Job(text, web=True)
    job.plan = AsyncMock()
    job.key = 1, "chat"
    job.db, job.token = Mock(), "test"
    job.db.progress.return_value = False
    return job


class BrowserTest(unittest.IsolatedAsyncioTestCase):
    async def test_explanation_and_absent_credentials_are_not_browser_commands(self):
        for text in ("Come fare uno screenshot di https://example.org/", "Riassumi https://example.org/",
                     "Schermata HOME", "Non fare screenshot di https://example.org/"):
            self.assertFalse(await browser.maybe_run(request(text)))

    async def test_all_gestures_must_be_present_in_the_request(self):
        text = 'Clicca su "Altro", compila il campo "Nome" con "Prova" e fai uno screenshot di https://example.org/'
        steps = [{"kind":"click","label":"Altro"},{"kind":"fill","label":"Nome","value":"Prova"}]
        job = request(text)
        job.plan.return_value = json.dumps({"actions":steps})
        self.assertEqual(await browser._steps(job, text), steps)
        for data in ([{"kind":"submit","label":"Altro"}], [], steps * 3,
                     [{"kind":"click","label":"Acquista"}],[{"kind":"fill","label":"Nome","value":"Modificato"}]):
            job.plan.return_value = json.dumps({"actions":data})
            with self.assertRaises(api.Failure):
                await browser._steps(job, text)

    async def test_single_public_https_address_and_new_file_only_on_success(self):
        with patch("studio_vm.enabled", return_value=True), patch("studio_tools.capabilities", return_value={"web":True}), \
             patch("studio_artifacts.list_files", return_value=[{"name":"private draft.csv"}]), \
             patch("studio_labnet.Reader.get", AsyncMock(return_value=b"<html><body>ok</body></html>")) as read, \
             patch("studio_render.capture", AsyncMock()) as capture, patch("studio_artifacts.store",return_value=[{"id":"c"}]) as store:
            for url in ("https://localhost/", "https://127.0.0.1/", "http://example.org/", "https://example.com/ https://example.org/",
                        "https://example.org/?q=private%20draft.csv", "https://example.org/ senza usare il web"):
                with self.assertRaises(api.Failure):
                    await browser.maybe_run(request("Fai uno screenshot di " + url))
            read.assert_not_awaited()
            job = request("Fai uno screenshot di https://example.org/")
            capture.return_value = {"png":b"incorrect","actions":[]}
            with self.assertRaises(api.Failure):
                await browser.maybe_run(job)
            store.assert_not_called()
            capture.return_value = {"png":b"\x89PNG\r\n\x1a\nabc","actions":[]}
            self.assertTrue(await browser.maybe_run(request(job.text)))
            self.assertEqual(store.call_args.args[-1][0][0], "schermata-example.org.png")

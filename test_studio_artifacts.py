"""Artifact persistence and isolation tests against the real SQLite Store."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

import studio_api
import studio_artifacts as artifacts


class ArtifactTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "chat.sqlite"
        self.db = studio_api.Store(self.path)
        artifacts.initialize(self.db)
        self.clock = patch("studio_artifacts.time.time", return_value=2_000_000_000)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.key = (15, "a" * 32)
        self.same_owner = (15, "b" * 32)
        self.same_chat_id = (18, "a" * 32)
        with self.db.connect(write=True) as conn:
            conn.executemany("INSERT INTO chats VALUES (?,?,'Test','')", (
                self.key, self.same_owner, self.same_chat_id,
            ))
        self.token = "turn-token"
        self.begin(self.key, self.token)

    def begin(self, key, token):
        self.db.begin(key, token, token, "send", "Crea un file", [], {})

    def finish(self, key, token):
        self.db.finish(key, token, {"status": "done"})

    def assert_failure(self, status, func, *args):
        with self.assertRaises(studio_api.Failure) as raised:
            func(*args)
        self.assertEqual(raised.exception.status, status)

    def test_roundtrip_reopen_and_name_collisions(self):
        initial = [("Riepilogo.csv", b"a,b\n1,2"), ("riepilogo.CSV", b"a,b\n3,4")]
        first, second = artifacts.store(self.db, self.key, self.token, initial)
        third, = artifacts.store(self.db, self.key, self.token, [("Riepilogo.csv", b"")])
        self.assertEqual([first["name"], second["name"], third["name"]],
                         ["Riepilogo.csv", "riepilogo (2).CSV", "Riepilogo (3).csv"])
        self.assertRegex(first["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(first["size"], len(initial[0][1]))
        self.assertEqual(first["sha256"], hashlib.sha256(initial[0][1]).hexdigest())
        self.assertEqual(first["expires_at"], self.now.return_value + 86400)

        reopened = studio_api.Store(self.path)
        artifacts.initialize(reopened)
        self.assertEqual(artifacts.list_files(reopened, self.key), [first, second, third])
        self.assertEqual(artifacts.download(reopened, self.key, first["id"]), (first, initial[0][1]))
        self.assertEqual(artifacts.inputs(reopened, self.key, [second["id"], first["id"]]),
                         [(second["name"], initial[1][1]), initial[0]])

    def test_only_live_owner_token_can_store(self):
        self.assert_failure(409, artifacts.store, self.db, self.key, "wrong", [("a.txt", b"")])
        self.assert_failure(409, artifacts.store, self.db, self.same_owner, self.token, [("a.txt", b"")])
        self.assert_failure(409, artifacts.store, self.db, self.same_chat_id, self.token, [("a.txt", b"")])
        self.assert_failure(409, artifacts.clear, self.db, self.key)
        self.db.stop(self.key)
        self.assert_failure(409, artifacts.store, self.db, self.key, self.token, [("a.txt", b"")])
        self.finish(self.key, self.token)
        self.assert_failure(409, artifacts.store, self.db, self.key, self.token, [("a.txt", b"")])
        self.begin(self.key, "retry")
        self.now.return_value += 46
        self.assert_failure(409, artifacts.store, self.db, self.key, "retry", [("a.txt", b"")])
        self.assertEqual(artifacts.list_files(self.db, self.key), [])

    def test_isolation_and_failed_batch_does_not_renew(self):
        first, = artifacts.store(self.db, self.key, self.token, [("privato.txt", b"one")])
        self.finish(self.key, self.token)
        self.begin(self.same_chat_id, "other")
        other, = artifacts.store(self.db, self.same_chat_id, "other", [("privato.txt", b"two")])
        self.now.return_value += 100
        for key in (self.same_owner, self.same_chat_id):
            self.assert_failure(404, artifacts.download, self.db, key, first["id"])
            self.assert_failure(404, artifacts.inputs, self.db, key, [first["id"]])
        self.assertEqual(artifacts.list_files(self.db, self.same_owner), [])
        self.assertEqual(artifacts.list_files(self.db, self.same_chat_id), [other])
        self.assert_failure(404, artifacts.inputs, self.db, self.key, [first["id"], other["id"]])
        self.assert_failure(400, artifacts.inputs, self.db, self.key, [first["id"], first["id"]])
        self.assert_failure(404, artifacts.download, self.db, self.key, "../privato.txt")
        self.assertEqual(artifacts.list_files(self.db, self.key), [first])

    def test_download_and_inputs_only_renew_own_chat(self):
        first, second = artifacts.store(self.db, self.key, self.token, [("a.txt", b"a"), ("b.txt", b"b")])
        self.finish(self.key, self.token)
        self.begin(self.same_owner, "peer")
        peer, = artifacts.store(self.db, self.same_owner, "peer", [("c.txt", b"c")])
        self.finish(self.same_owner, "peer")
        self.now.return_value += 100
        self.assertEqual(artifacts.list_files(self.db, self.key), [first, second])
        self.assertEqual(artifacts.inputs(self.db, self.key, []), [])
        meta, raw = artifacts.download(self.db, self.key, first["id"])
        self.assertEqual(raw, b"a")
        self.assertEqual(meta["expires_at"], first["expires_at"] + 100)
        self.assertEqual(artifacts.list_files(self.db, self.key)[1]["expires_at"], meta["expires_at"])
        self.now.return_value += 100
        artifacts.inputs(self.db, self.key, [second["id"]])
        self.assertEqual(artifacts.list_files(self.db, self.key)[0]["expires_at"], first["expires_at"] + 200)
        self.assertEqual(artifacts.list_files(self.db, self.same_owner), [peer])

    def test_expiry_boundary_and_fresh_job_hold(self):
        one, two = artifacts.store(self.db, self.key, self.token, [("a.txt", b"a"), ("b.txt", b"b")])
        self.assertEqual(artifacts.expires(self.db, one["expires_at"] - 1), 0)
        self.now.return_value = one["expires_at"]
        self.assertEqual(artifacts.list_files(self.db, self.key), [])
        self.assert_failure(404, artifacts.download, self.db, self.key, one["id"])
        self.db.progress(self.key, self.token, reply="{}")
        self.assertEqual(artifacts.expires(self.db), 0)
        self.assertEqual(artifacts.list_files(self.db, self.key), [one, two])
        self.assert_failure(409, artifacts.clear, self.db, self.key)
        self.now.return_value += 46
        self.assertEqual(artifacts.expires(self.db), 2)
        self.assertEqual(artifacts.expires(self.db), 0)
        self.assertEqual(artifacts.list_files(self.db, self.key), [])

    def test_manual_clear_and_chat_cascade(self):
        artifacts.store(self.db, self.key, self.token, [("a.txt", b"a"), ("b.txt", b"b")])
        self.finish(self.key, self.token)
        self.assertEqual(artifacts.clear(self.db, self.key), 2)
        self.assertEqual(artifacts.clear(self.db, self.key), 0)
        self.begin(self.key, "later")
        artifacts.store(self.db, self.key, "later", [("c.pdf", b"pdf")])
        self.finish(self.key, "later")
        self.db.chats(self.key, "DELETE")
        self.assert_failure(404, artifacts.list_files, self.db, self.key)
        self.assert_failure(404, artifacts.clear, self.db, self.key)
        with self.db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM studio_artifact_files").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM studio_artifact_scopes").fetchone()[0], 0)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_bad_filenames_and_native_executables_leave_no_output(self):
        invalid = (
            ("../segreto.txt", 400), ("x\\a.txt", 400), ("C:a.txt", 400), ("x／a.txt", 400),
            ("a\nb.txt", 400), ('a"b.txt', 400), ("CON.txt", 400), ("COM¹.csv", 400),
            ("…txt", 400), ("a.txt ", 400), (".hidden.txt", 400), ("\ud800.txt", 400),
            ("a.exe", 415), ("a.xlsm", 415), ("a", 415),
        )
        for name, status in invalid:
            with self.subTest(name=name):
                self.assert_failure(
                    status, artifacts.store, self.db, self.key, self.token, [("a.txt", b"safe"), (name, b"")]
                )
        self.assert_failure(415, artifacts.store, self.db, self.key, self.token, [("fake.txt", b"\x7fELF")])
        self.assertEqual(artifacts.list_files(self.db, self.key), [])

    def test_file_batch_and_input_size_limits(self):
        with patch.multiple(artifacts, MAX_FILE_BYTES=12, MAX_BATCH_BYTES=20):
            first, second = artifacts.store(
                self.db, self.key, self.token, [("a.txt", b"a" * 12), ("b.txt", b"b" * 8)]
            )
            third, = artifacts.store(self.db, self.key, self.token, [("c.txt", b"c")])
            self.assert_failure(413, artifacts.store, self.db, self.key, self.token, [("d.txt", b"d" * 13)])
            self.assert_failure(
                413, artifacts.store, self.db, self.key, self.token, [("d.txt", b"d" * 12), ("e.txt", b"e" * 9)]
            )
            self.assert_failure(413, artifacts.store, self.db, self.key, self.token, [("d.txt", b"d")] * 7)
            self.assert_failure(413, artifacts.inputs, self.db, self.key, [first["id"], second["id"], third["id"]])
            self.assert_failure(413, artifacts.inputs, self.db, self.key, [first["id"]] * 7)
            self.assertEqual(artifacts.inputs(self.db, self.key, [first["id"], second["id"]]),
                             [("a.txt", b"a" * 12), ("b.txt", b"b" * 8)])
            self.assertEqual(artifacts.list_files(self.db, self.key), [first, second, third])

    def test_chat_owner_and_global_quotas(self):
        with patch.multiple(artifacts, MAX_CHAT_FILES=2, MAX_OWNER_BYTES=8, MAX_TOTAL_BYTES=10):
            artifacts.store(self.db, self.key, self.token, [("a.txt", b"abc"), ("b.txt", b"def")])
            self.assert_failure(409, artifacts.store, self.db, self.key, self.token, [("c.txt", b"")])
            self.finish(self.key, self.token)
            self.begin(self.same_owner, "second")
            self.assert_failure(409, artifacts.store, self.db, self.same_owner, "second", [("c.txt", b"ghi")])
            artifacts.store(self.db, self.same_owner, "second", [("d.txt", b"gh")])
            self.begin(self.same_chat_id, "other")
            self.assert_failure(507, artifacts.store, self.db, self.same_chat_id, "other", [("e.txt", b"ijk")])
            self.assertEqual(artifacts.list_files(self.db, self.same_chat_id), [])
            artifacts.clear(self.db, self.key)
            self.assertEqual(len(artifacts.store(
                self.db, self.same_chat_id, "other", [("e.txt", b"ijk")]
            )), 1)

    def test_concurrent_batches_cannot_exceed_quota_or_overwrite_names(self):
        barrier = Barrier(3)

        def save(data):
            barrier.wait(timeout=5)
            try:
                meta, = artifacts.store(self.db, self.key, self.token, [("a.txt", data)])
            except studio_api.Failure as exc:
                return exc.status
            return meta["name"]

        with patch.object(artifacts, "MAX_OWNER_BYTES", 2), ThreadPoolExecutor(3) as executor:
            outcomes = list(executor.map(save, (b"1", b"2", b"3")))
        self.assertCountEqual(outcomes, ["a.txt", "a (2).txt", 409])
        self.assertEqual(len(artifacts.list_files(self.db, self.key)), 2)


if __name__ == "__main__":
    unittest.main()

"""Storage integration tests. Opt in with ERIC_TEST_DATABASE=1; no remote model calls.

Only temporary folders owned by each test are added to the project's database.
Their rows are cascade-deleted in cleanup; the real demo index is only read.
"""
from contextlib import contextmanager, redirect_stdout, redirect_stderr
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from psycopg.types.json import Jsonb

import search
from index_storage import IndexStorage, atomic_json
from vector_database import DatabaseError, VectorDatabase, folder_id, revision
from rag import RagService, select_sources
from unittest.mock import Mock


class ConfigurationTests(unittest.TestCase):
    def test_rejects_another_database_before_connecting(self):
        with self.assertRaises(DatabaseError):
            VectorDatabase("postgresql://localhost/Extracto")


@unittest.skipUnless(os.environ.get("ERIC_TEST_DATABASE") == "1", "PostgreSQL integration is opt-in")
class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = VectorDatabase.from_env(search.ENV_FILE)
        self.assertIsNotNone(self.db)
        self.temp = tempfile.TemporaryDirectory(prefix="eric-pg-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folders = []
        self.addCleanup(self.clean_rows)
        source = search.HERE.parent / "demo-pequena"
        self.source_dir = search.index_dir(source)
        self.original = json.loads((self.source_dir / "index.json").read_text(encoding="utf-8"))
        self.vectors = np.load(self.source_dir / "vectors.npy", allow_pickle=False)
        self.assertEqual(self.vectors.shape, (9, search.DIMENSIONS))
        self.addCleanup(patch.stopall)
        patch.object(search, "INDEXES", self.root / "indexes").start()
        search.INDEXES.mkdir()
        patch.object(search, "urlopen", side_effect=AssertionError("No API calls in these tests")).start()
        self.folder, self.data, self.directory = self.seed("first")

    def clean_rows(self):
        with self.db.connect() as conn:
            for folder in self.folders:
                conn.execute("DELETE FROM carpetas WHERE id = %s", (folder_id(folder),))

    def seed(self, name):
        folder = self.root / name
        shutil.copytree(search.HERE.parent / "demo-pequena", folder)
        self.folders.append(folder)
        data = deepcopy(self.original)
        data["folder"] = str(folder)
        for item in data["items"]:
            item["path"] = str(folder / item["rel"])
            stat = Path(item["path"]).stat()
            item.update(size=stat.st_size, mtime=stat.st_mtime_ns)
        data["revision"] = revision(data, self.vectors)
        directory = search.index_dir(folder)
        directory.mkdir()
        shutil.copytree(self.source_dir / "thumbs", directory / "thumbs")
        np.save(directory / "vectors.npy", self.vectors)
        atomic_json(directory / "index.json", data)
        self.db.sync(data, self.vectors, directory)
        return folder, data, directory

    def rows(self, folder=None):
        with self.db.connect() as conn:
            return conn.execute("""
                SELECT e.id AS element_id, e.ruta_relativa, e.pagina,
                       b.id, b.modalidad, b.orden, b.contenido, b.vector::text AS vector
                FROM elementos e JOIN embeddings b ON b.elemento_id=e.id
                WHERE e.carpeta_id=%s ORDER BY b.id
                """, (folder_id(folder or self.folder),)).fetchall()

    def build(self, index, folder=None, model=None):
        if model is None:
            class NoEmbedding:
                device = "test-no-api"

                def embed_images(self, *args):
                    raise AssertionError("Unchanged files must reuse their embeddings")

                embed_documents = embed_images
            model = NoEmbedding()
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            index.build(folder or self.folder, model)

    def candidate(self):
        data = deepcopy(self.data)
        data["items"][0]["name"] = "updated-name.jpg"
        data["revision"] = revision(data, self.vectors)
        storage = IndexStorage(self.directory)
        staged = storage.prepare()
        shutil.copytree(self.directory / "thumbs", staged / "thumbs", dirs_exist_ok=True)
        np.save(staged / "vectors.npy", self.vectors)
        atomic_json(staged / "index.json", data)
        return data, storage

    def test_idempotence_exact_vectors_and_cosine_retrieval(self):
        before = self.rows()
        result = self.db.sync(self.data, self.vectors, self.directory)
        self.assertTrue(result["unchanged"])
        self.assertEqual(self.rows(), before)
        for row in before:
            vector = np.array(json.loads(row["vector"]), dtype=np.float32)
            self.assertTrue(any(np.array_equal(vector, original) for original in self.vectors))
        result = self.db.nearest(self.folder, self.vectors[0], search.settings(), 9)
        q = self.vectors[0].astype(np.float64)
        v = self.vectors.astype(np.float64)
        expected = (v @ q) / (np.linalg.norm(v, axis=1) * np.linalg.norm(q))
        np.testing.assert_allclose([r["similitud"] for r in result], sorted(expected, reverse=True), atol=1e-6)
        self.assertAlmostEqual(result[0]["similitud"], 1, places=6)
        self.assertEqual(self.db.nearest(self.folder, q, {**search.settings(), "chunk": 99}), [])

    def test_failed_transaction_retains_previous_rows(self):
        before = self.rows()
        data = deepcopy(self.data)
        data["items"][0]["name"] = "changed"
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            with self.db.transaction(data, self.vectors, self.directory):
                raise RuntimeError("force rollback")
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.db.current_revision(self.folder), self.data["revision"])

    def test_reindex_reuses_vectors_and_keeps_ids(self):
        before = self.rows()
        index = search.Index(self.db)
        self.build(index)
        self.assertEqual(index.progress["phase"], "Done", index.progress)
        self.assertEqual(index.stats["reused"], 7)
        self.assertEqual({r["id"] for r in self.rows()}, {r["id"] for r in before})
        self.assertEqual(index.database_status["state"], "synced")

    def test_add_modify_delete_and_empty_keep_other_folder(self):
        other, _, _ = self.seed("second")
        other_rows = self.rows(other)
        photos = [it for it in self.data["items"] if it["type"] != "pdf"]
        (self.folder / photos[0]["rel"]).unlink()
        changed = self.folder / photos[1]["rel"]
        Image.new("RGB", (16, 16), "red").save(changed)
        new = self.folder / "added.jpg"
        Image.new("RGB", (12, 12), "blue").save(new)
        calls = []

        class DummyModel:
            device = "test-no-api"

            def embed_images(self, paths, batch):
                calls.extend(paths)
                return np.tile(np.eye(1, search.DIMENSIONS, dtype=np.float32), (len(paths), 1))

            def embed_documents(self, *args):
                raise AssertionError("Unchanged PDF text must be reused")

        index = search.Index(self.db)
        self.build(index, model=DummyModel())
        self.assertEqual(index.progress["phase"], "Done", index.progress)
        self.assertEqual(len(calls), 2)
        self.assertEqual(index.stats["reused"], 5)
        paths = {row["ruta_relativa"] for row in self.rows()}
        self.assertNotIn(os.path.normcase(photos[0]["rel"]), paths)
        self.assertIn("added.jpg", paths)
        self.assertEqual(self.rows(other), other_rows)
        self.assertTrue(all(Path(r["archivo"]).is_relative_to(self.folder)
                            for r in self.db.nearest(self.folder, self.vectors[0], search.settings())))
        for file in search.find_files(self.folder):
            file.unlink()
        self.build(index)
        self.assertEqual(index.progress["phase"], "Done", index.progress)
        self.assertEqual(self.rows(), [])
        self.assertEqual(index.rank(self.vectors[0], 24), [])
        self.assertEqual(self.rows(other), other_rows)

    def test_local_publish_failure_rolls_back_database_and_files(self):
        before = self.rows()
        data, storage = self.candidate()
        original_json = (self.directory / "index.json").read_bytes()
        promote = storage._promote

        def fail_after_rename():
            promote()
            raise OSError("Injected disk failure")

        with storage.lock(), patch.object(storage, "_promote", side_effect=fail_after_rename):
            with self.assertRaises(OSError):
                storage.publish(data, self.vectors, self.db)
        self.assertEqual((self.directory / "index.json").read_bytes(), original_json)
        self.assertEqual(self.rows(), before)
        self.assertFalse(storage.backup.exists())
        self.assertFalse(storage.pending.exists())

    def test_lost_commit_reply_recovers_committed_snapshot(self):
        data, storage = self.candidate()
        db = self.db

        class LostReply:
            @contextmanager
            def transaction(self, *args):
                with db.transaction(*args) as result:
                    yield result
                raise DatabaseError("Simulated lost COMMIT reply")

            current_revision = db.current_revision

        with storage.lock():
            result = storage.publish(data, self.vectors, LostReply())
        self.assertTrue(result["recovered"])
        self.assertEqual(self.db.current_revision(self.folder), data["revision"])
        self.assertEqual(IndexStorage._revision(self.directory), data["revision"])
        self.assertFalse(storage.journal.exists())

    def test_interruption_recovers_committed_candidate_before_local_promotion(self):
        data, storage = self.candidate()
        self.db.sync(data, self.vectors, self.directory)
        atomic_json(storage.journal, {"folder": str(self.folder), "revision": data["revision"], "database": True})
        with storage.lock():
            self.assertTrue(storage.recover(self.db))
            self.assertFalse(storage.recover(self.db))
        self.assertEqual(IndexStorage._revision(self.directory), data["revision"])
        self.assertFalse(storage.backup.exists())

    def test_offline_recovery_restores_previous_then_cleans_uncommitted_candidate(self):
        data, storage = self.candidate()
        atomic_json(storage.journal, {"folder": str(self.folder), "revision": data["revision"], "database": True})
        storage._promote()  # Crash before DB commit.
        with patch.object(self.db, "current_revision", side_effect=DatabaseError("offline")):
            with self.assertRaises(DatabaseError):
                storage.recover(self.db)
        self.assertEqual(IndexStorage._revision(self.directory), self.data["revision"])
        self.assertTrue(storage.journal.exists())
        self.assertTrue(storage.pending.exists())
        storage.recover(self.db)
        self.assertFalse(storage.pending.exists())
        self.assertFalse(storage.journal.exists())

    def test_corrupt_source_preserves_last_valid_state(self):
        original_json = (self.directory / "index.json").read_bytes()
        before = self.rows()
        (self.folder / "corrupt.jpg").write_bytes(b"not an image")
        index = search.Index(self.db)
        index.load(self.folder)
        self.build(index)
        self.assertEqual(index.progress["phase"], "Error")
        self.assertEqual((self.directory / "index.json").read_bytes(), original_json)
        self.assertEqual(self.rows(), before)
        self.assertTrue(index.rank(self.vectors[0], 24))
        self.assertFalse(IndexStorage(self.directory).pending.exists())

    def test_invalid_vectors_and_offline_preflight_do_not_replace_index(self):
        before = self.rows()
        with self.assertRaises(DatabaseError):
            self.db.sync(self.data, self.vectors[:, :768], self.directory)
        index = search.Index(self.db)
        with patch.object(self.db, "current_revision", side_effect=DatabaseError("offline")):
            self.build(index)
        self.assertEqual(index.progress["phase"], "Error")
        self.assertEqual(self.rows(), before)

    def test_old_model_is_rejected_even_if_dimensions_match(self):
        before = self.rows()
        old = deepcopy(self.data)
        old["settings"]["model"] = "nvidia/llama-nemotron-embed-vl-1b-v2:free"
        with self.assertRaisesRegex(DatabaseError, "modelo"):
            self.db.sync(old, self.vectors, self.directory)
        self.assertEqual(self.rows(), before)

    def test_schema_migration_is_repeatable_and_preserves_vectors(self):
        before = self.rows()
        self.db.initialize()
        self.db.initialize()
        self.assertEqual(self.rows(), before)
        with self.db.connect() as conn:
            dims = conn.execute("""
                SELECT DISTINCT vector_dims(b.vector) AS dimensions FROM embeddings b
                JOIN elementos e ON e.id=b.elemento_id WHERE e.carpeta_id=%s
                """, (folder_id(self.folder),)).fetchall()
        self.assertEqual([row["dimensions"] for row in dims], [search.DIMENSIONS])

    def test_old_folder_dimensions_are_not_compared_with_new_query(self):
        other, data, _ = self.seed("old-model-folder")
        old_settings = {**data["settings"], "model": "old/embedding-model", "dimensions": 2048}
        vector = json.dumps([1.0] + [0.0] * 2047)
        with self.db.connect() as conn:
            conn.execute("""
                UPDATE embeddings SET vector=%s::vector
                WHERE elemento_id IN (SELECT id FROM elementos WHERE carpeta_id=%s)
                """, (vector, folder_id(other)))
            conn.execute("""
                UPDATE carpetas SET modelo=%s, dimensiones=2048, configuracion=%s WHERE id=%s
                """, (old_settings["model"], Jsonb(old_settings), folder_id(other)))
        results = self.db.nearest(self.folder, self.vectors[0], search.settings())
        self.assertTrue(results)
        self.assertTrue(all(Path(row["archivo"]).is_relative_to(self.folder) for row in results))
        self.assertEqual(self.db.nearest(other, self.vectors[0], search.settings()), [])
        with self.assertRaises(DatabaseError):
            self.db.rag_candidates(other, self.vectors[0], search.settings(), data["revision"])

    def test_same_revision_failure_before_promotion_preserves_local_files(self):
        storage = IndexStorage(self.directory)
        staged = storage.prepare()
        shutil.copytree(self.directory, staged, dirs_exist_ok=True)
        with patch.object(storage, "_promote", side_effect=OSError("failure before rename")):
            storage.publish(self.data, self.vectors, self.db)
        self.assertEqual(IndexStorage._revision(self.directory), self.data["revision"])
        self.assertFalse(storage.pending.exists())

    def test_offline_after_committed_cleanup_keeps_only_available_snapshot(self):
        data, storage = self.candidate()
        self.db.sync(data, self.vectors, self.directory)
        atomic_json(storage.journal, {"folder": str(self.folder), "revision": data["revision"], "database": True})
        storage._promote()
        shutil.rmtree(storage.backup)  # Crash after backup cleanup, before removing journal.
        with patch.object(self.db, "current_revision", side_effect=DatabaseError("offline")):
            with self.assertRaises(DatabaseError):
                storage.recover(self.db)
        self.assertEqual(IndexStorage._revision(self.directory), data["revision"])
        self.assertTrue(storage.journal.exists())
        self.assertTrue(storage.recover(self.db))
        self.assertFalse(storage.journal.exists())

    def test_failed_recovery_promotion_keeps_previous_snapshot_for_retry(self):
        data, storage = self.candidate()
        self.db.sync(data, self.vectors, self.directory)
        atomic_json(storage.journal, {"folder": str(self.folder), "revision": data["revision"], "database": True})

        def fail_halfway():
            storage.directory.rename(storage.backup)
            raise OSError("Directory temporarily locked")

        with patch.object(storage, "_promote", side_effect=fail_halfway):
            with self.assertRaises(OSError):
                storage.recover(self.db)
        self.assertEqual(IndexStorage._revision(self.directory), self.data["revision"])
        self.assertTrue(storage.journal.exists())
        self.assertTrue(storage.recover(self.db))
        self.assertEqual(IndexStorage._revision(self.directory), data["revision"])

    def test_rag_rankings_are_folder_scoped_and_revision_checked(self):
        self.seed("other-rag-folder")
        rankings = self.db.rag_candidates(self.folder, self.vectors[0], search.settings(), self.data["revision"])
        self.assertEqual(len(rankings["image"]), 7)
        self.assertEqual(len(rankings["text"]), 2)
        self.assertTrue(all(Path(row["metadatos"]["path"]).is_relative_to(self.folder)
                            for rows in rankings.values() for row in rows))
        self.assertLessEqual(len(select_sources(rankings)), 6)
        with self.assertRaises(DatabaseError):
            self.db.rag_candidates(self.folder, self.vectors[0], search.settings(), "obsolete")

    def test_rag_uses_real_pg_snapshot_without_changing_rows(self):
        before = self.rows()
        index = search.Index(self.db)
        index.load(self.folder)
        embedding = Mock()
        embedding.ready.return_value = True
        embedding.embed_query.return_value = self.vectors[0]
        generator = Mock(model="test-no-api", error="")

        def answer(question, evidence):
            self.assertTrue(all(s["image"]["image_url"]["url"].startswith("data:image/jpeg;base64,")
                                for s in evidence))
            self.assertLessEqual(len(evidence), 6)
            return {"answer": "Respuesta de prueba [S1]", "sufficient": True, "citations": ["S1"],
                    "model": "test-no-api", "cost_usd": 0}

        generator.answer.side_effect = answer
        service = RagService(embedding, index, search.settings(), generator)
        result = service.ask("prueba de almacenamiento", str(self.folder), index.revision)
        self.assertEqual(len(result["sources"]), 1)
        self.assertEqual(self.rows(), before)


if __name__ == "__main__":
    unittest.main()

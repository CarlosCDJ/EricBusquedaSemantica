"""Folder selection tests: local HTTP and dummy vectors; never call OpenRouter."""
import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import search


class FolderSelectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.indexes = self.root / "indexes"
        self.indexes.mkdir()
        self.addCleanup(patch.stopall)
        patch.object(search, "INDEXES", self.indexes).start()
        patch.object(search, "online", return_value=False).start()
        patch.object(search, "urlopen", side_effect=AssertionError("No external API in tests")).start()
        self.done = threading.Event()
        self.requested = []
        self.inputs = []
        done, requested, inputs = self.done, self.requested, self.inputs

        class Model:
            status, error, device = "ready", "", "test"

            def ready(self):
                return True

            def embed_images(self, paths, batch=1):
                inputs.extend(paths)
                return np.tile(np.pad([0.6, 0.8], (0, search.DIMENSIONS - 2)), (len(paths), 1))

            def embed_documents(self, texts, batch=1):
                inputs.extend(texts)
                return np.tile(np.pad([0.8, 0.6], (0, search.DIMENSIONS - 2)), (len(texts), 1))

            def embed_query(self, text):
                raise AssertionError("Empty indexes should not need a query embedding")

        class Index(search.Index):
            def build(self, folder, model):
                requested.append(folder)
                try:
                    super().build(folder, model)
                finally:
                    done.set()

        self.index = Index()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), search.make_handler(Model(), self.index))
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join, 5)
        self.addCleanup(self.server.shutdown)

    def request(self, endpoint, data=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            conn.request("GET" if data is None else "POST", endpoint,
                         None if data is None else json.dumps(data),
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_small_folder_selection_build_and_status_keep_same_path(self):
        folder = search.HERE.parent / "demo-pequena"
        # The previously loaded index must not determine the next build's folder.
        self.index.folder = search.HERE.parent / "demo-folder"
        with patch.object(search, "pick_folder", return_value=str(folder)):
            code, picked = self.request("/pick-folder", {})
        self.assertEqual(code, 200)
        code, info = self.request("/folder-info", picked)
        self.assertEqual(code, 200)
        self.assertEqual((info["files"], info["images"], info["pdfs"]), (7, 4, 3))
        code, started = self.request("/index", {"folder": info["folder"], "rebuild": True})
        self.assertEqual(code, 200)
        self.assertTrue(self.done.wait(15))
        self.assertEqual(self.index.progress["phase"], "Done", self.index.progress)
        self.assertEqual(self.requested, [folder])
        self.assertEqual(started["folder"], str(folder))
        self.assertEqual(self.index.progress["folder"], str(folder))
        self.assertEqual(self.index.progress["files"], 7)
        self.assertEqual(len(self.index.items), 7)
        self.assertTrue(all(Path(item["path"]).is_relative_to(folder) for item in self.index.items))
        _, status = self.request("/status")
        self.assertEqual(status["progress"]["folder"], status["index"]["folder"])

    def test_large_and_project_folders_remain_selectable(self):
        project = search.HERE.parent
        self.assertEqual(search.selected_folder(str(project)), project)
        code, info = self.request("/folder-info", {"folder": str(project / "demo-folder")})
        self.assertEqual(code, 200)
        self.assertEqual(info["files"], 332)
        self.assertEqual(self.requested, [])
        self.assertEqual(self.inputs, [])

    def test_cancel_or_missing_path_never_becomes_working_directory(self):
        with patch.object(search, "pick_folder", return_value=None):
            self.assertEqual(self.request("/pick-folder", {}), (200, {"folder": None}))
        for value in (None, "", "  ", ".", "demo-pequena"):
            with self.subTest(value=value):
                code, _ = self.request("/index", {"folder": value, "rebuild": True})
                self.assertEqual(code, 400)
        self.assertEqual(self.requested, [])
        self.assertEqual(self.inputs, [])

    def test_empty_folder_completes_without_embeddings(self):
        folder = self.root / "empty"
        folder.mkdir()
        code, info = self.request("/folder-info", {"folder": str(folder)})
        self.assertEqual((code, info["files"]), (200, 0))
        code, _ = self.request("/index", {"folder": info["folder"], "rebuild": True})
        self.assertEqual(code, 200)
        self.assertTrue(self.done.wait(10))
        self.assertEqual(self.index.progress["phase"], "Done", self.index.progress)
        self.assertEqual(self.inputs, [])
        self.assertEqual(self.request("/search?q=anything"), (200, {"ms": 0, "results": []}))

    def test_native_picker_preserves_path_and_cancellation(self):
        with patch.object(search.sys, "platform", "win32"):
            for folder in (str(search.HERE.parent / "demo-pequena"), None, "C:\\fotos de José"):
                with self.subTest(folder=folder), patch.object(
                    search.subprocess, "run", return_value=SimpleNamespace(stdout=json.dumps(folder))
                ) as run:
                    self.assertEqual(search.pick_folder(), folder)
                    self.assertEqual(Path(run.call_args.args[0][-1]).name, "folder_picker.py")


if __name__ == "__main__":
    unittest.main()

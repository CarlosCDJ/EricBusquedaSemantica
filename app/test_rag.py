"""Offline RAG and HTTP contract tests. Provider responses are explicitly simulated."""
import http.client
from http.server import ThreadingHTTPServer
import io
import json
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

import numpy as np
from PIL import Image

import rag
import search
from vector_database import DatabaseError, element_id


class Response:
    def __init__(self, answer=None, finish="stop"):
        self.result = {"choices": [{"finish_reason": finish, "message": {"content": json.dumps(
            answer or {"sufficient": True, "answer": "El plan cuesta 99 al mes [S1].", "citations": ["S1"]})}}],
                       "usage": {"cost": 0}}

    def __enter__(self):
        return io.BytesIO(json.dumps(self.result).encode())

    def __exit__(self, *args):
        pass


class OllamaResponse(Response):
    def __init__(self, answer=None, finish="stop"):
        super().__init__(answer, finish)
        self.result = {"message": self.result["choices"][0]["message"],
                       "done": True, "done_reason": finish}


class RagTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="eric-rag-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        config = self.root / ".env"
        config.write_text(f"RAG_PROVIDER=openrouter\nOPENROUTER_API_KEY=test-secret\nRAG_MODEL={rag.DEFAULT_MODEL}\n")
        self.generator = rag.AnswerModel(config)
        self.folder = self.root / "documents"
        self.folder.mkdir()
        self.directory = self.root / "indexes" / "snapshot"
        (self.directory / "thumbs").mkdir(parents=True)
        Image.new("RGB", (40, 30), "white").save(self.directory / "thumbs" / "00000.jpg")
        Image.new("RGB", (40, 30), "white").save(self.folder / "source.jpg")
        stat = (self.folder / "source.jpg").stat()
        self.item = {"rel": "source.jpg", "path": str(self.folder / "source.jpg"), "name": "source.jpg",
                     "type": "screenshot", "thumb": "00000.jpg", "size": stat.st_size, "mtime": stat.st_mtime_ns}
        self.index = search.Index()
        self.index.folder, self.index.dir = self.folder, self.directory
        self.index.items = [self.item]
        self.index.rows = [{"item": 0, "kind": "image"}]
        self.index.vectors = np.eye(1, search.DIMENSIONS, dtype=np.float32)
        self.index.revision = "revision-a"
        self.db = Mock()
        self.db.rag_scope.return_value = {"items": 1}
        row = {"elemento_id": element_id(self.folder, "source.jpg"), "metadatos": self.item,
               "contenido": "El plan profesional cuesta 99 al mes.", "orden": 0, "similitud": 0.8}
        self.db.rag_candidates.return_value = {"image": [{**row, "contenido": ""}], "text": [row]}
        self.index.database = self.db
        self.embedding = Mock(status="ready", error="", device="test")
        self.embedding.ready.return_value = True
        self.embedding.embed_query.return_value = self.index.vectors[0]
        self.service = rag.RagService(self.embedding, self.index, search.settings(), self.generator)
        self.network = patch.object(rag, "urlopen", return_value=Response())
        self.urlopen = self.network.start()
        self.addCleanup(self.network.stop)
        self.online = patch.object(search, "online", return_value=False)
        self.online.start()
        self.addCleanup(self.online.stop)

    def ask(self, question="¿Qué plan cuesta 99 al mes?"):
        return self.service.ask(question, str(self.folder), self.index.revision)

    def use_ollama(self):
        config = self.root / ".env"
        config.write_text(f"RAG_PROVIDER=ollama\nOLLAMA_MODEL={rag.DEFAULT_OLLAMA_MODEL}\n"
                          f"OLLAMA_BASE_URL={rag.OLLAMA_BASE_URL}\n"
                          f"OPENROUTER_API_KEY=test-secret\nRAG_MODEL={rag.DEFAULT_MODEL}\n")
        self.generator = rag.AnswerModel(config)
        self.service.answer_model = self.generator
        self.urlopen.return_value = OllamaResponse()

    def test_question_uses_db_evidence_images_and_validated_sources(self):
        result = self.ask()
        self.assertTrue(result["sufficient"])
        self.assertEqual(len(result["sources"]), 1)
        self.assertEqual(result["sources"][0]["id"], 0)
        self.assertNotIn("path", result["sources"][0])
        self.assertEqual(result["revision"], self.index.revision)
        self.embedding.embed_query.assert_called_once()
        self.db.rag_candidates.assert_called_once()
        payload = json.loads(self.urlopen.call_args.args[0].data)
        self.assertEqual(payload["model"], rag.DEFAULT_MODEL)
        self.assertTrue(payload["reasoning"]["enabled"])
        self.assertGreaterEqual(payload["max_tokens"], 8192)
        self.assertGreaterEqual(self.urlopen.call_args.kwargs["timeout"], 180)
        self.assertTrue(self.generator.status()["reasoning_enabled"])
        self.assertEqual(len(payload["messages"]), 2)
        parts = payload["messages"][1]["content"]
        self.assertEqual(sum(p["type"] == "image_url" for p in parts), 1)
        self.assertIn("99 al mes", parts[1]["text"])
        self.assertNotIn(str(self.folder), json.dumps(payload))
        self.assertTrue(payload["provider"]["require_parameters"])
        self.assertEqual(self.db.rag_scope.call_count, 2)

    def test_reasoning_is_separate_from_the_validated_final_answer(self):
        self.urlopen.return_value.result["choices"][0]["message"]["reasoning"] = "Simulated reasoning"
        result = self.ask()
        self.assertEqual(result["answer"], "El plan cuesta 99 al mes [S1].")
        self.assertNotIn("reasoning", result)

    def test_invalid_citations_or_truncated_generation_are_visible_errors(self):
        responses = [
            Response({"sufficient": True, "answer": "Inventado [S99].", "citations": ["S99"]}),
            Response({"sufficient": True, "answer": "Respuesta sin fuente.", "citations": []}),
            Response(finish="length"),
            Response({"sufficient": "yes", "answer": "Dato [S1]", "citations": ["S1"]}),
        ]
        for response in responses:
            with self.subTest(response=response.result):
                self.urlopen.return_value = response
                with self.assertRaises(rag.RagError) as error:
                    self.ask()
                self.assertEqual(error.exception.status, 502)

    def test_structured_citations_are_rendered_if_inline_markers_are_omitted(self):
        self.urlopen.return_value = Response({"sufficient": True, "answer": "El plan cuesta 99 al mes.",
                                             "citations": ["S1"]})
        result = self.ask()
        self.assertIn("Fuentes: [S1]", result["answer"])
        self.assertEqual(result["sources"][0]["citation"], "S1")

    def test_no_evidence_is_not_a_provider_error(self):
        self.urlopen.return_value = Response({"sufficient": False, "answer": "", "citations": []})
        result = self.ask()
        self.assertFalse(result["sufficient"])
        self.assertEqual(result["answer"], rag.NO_EVIDENCE)
        self.assertEqual(result["sources"], [])

    def test_quota_error_does_not_expose_response_or_retry(self):
        self.urlopen.side_effect = HTTPError(rag.CHAT_URL, 429, "error", {}, io.BytesIO(b"test-secret"))
        with self.assertRaises(rag.RagError) as error:
            self.ask()
        self.assertIn("cuota", str(error.exception))
        self.assertNotIn("test-secret", str(error.exception))
        self.urlopen.assert_called_once()

    def test_ollama_uses_text_and_schema_without_images_or_cloud_credentials(self):
        self.use_ollama()
        # Numerous visual-only hits must not displace the one readable page.
        row = self.db.rag_candidates.return_value["image"][0]
        self.db.rag_candidates.return_value["image"] = [
            {**row, "elemento_id": f"visual-{i}"} for i in range(12)]
        with patch.object(rag, "image_content", side_effect=AssertionError("Text mode must not read images")):
            result = self.ask()
        self.assertTrue(result["sufficient"])
        self.assertEqual(result["examined"], 1)
        self.assertEqual(result["sources"][0]["citation"], "S1")
        self.assertEqual(result["model"], rag.DEFAULT_OLLAMA_MODEL)
        self.assertIsNone(result["cost_usd"])
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.full_url, rag.OLLAMA_BASE_URL + "/api/chat")
        self.assertIsNone(request.get_header("Authorization"))
        payload = json.loads(request.data)
        self.assertEqual(payload["model"], rag.DEFAULT_OLLAMA_MODEL)
        self.assertIsInstance(payload["messages"][1]["content"], str)
        self.assertIn("99 al mes", payload["messages"][1]["content"])
        self.assertNotIn("image", payload["messages"][1]["content"])
        self.assertNotIn("test-secret", request.data.decode())
        self.assertNotIn(str(self.folder), payload["messages"][1]["content"])
        self.assertEqual(payload["format"]["properties"]["citations"]["items"]["enum"], ["S1"])
        self.assertFalse(payload["stream"])
        self.assertFalse(payload["think"])
        self.assertFalse(self.generator.status()["supports_images"])
        self.assertFalse(self.generator.status()["reasoning_enabled"])

    def test_ollama_explains_visual_only_collection_without_generating(self):
        self.use_ollama()
        self.db.rag_candidates.return_value["text"] = []
        result = self.ask()
        self.assertFalse(result["sufficient"])
        self.assertEqual(result["answer"], rag.NO_TEXT_EVIDENCE)
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["examined"], 0)
        self.urlopen.assert_not_called()

    def test_ollama_also_rejects_unknown_citations_and_incomplete_answers(self):
        self.use_ollama()
        responses = [
            OllamaResponse({"sufficient": True, "answer": "Inventado [S99].", "citations": ["S99"]}),
            OllamaResponse({"sufficient": True, "answer": "Sin fuente.", "citations": []}),
            OllamaResponse(finish="length"),
        ]
        unfinished = OllamaResponse()
        unfinished.result["done"] = False
        responses.append(unfinished)
        for response in responses:
            with self.subTest(response=response.result):
                self.urlopen.return_value = response
                with self.assertRaises(rag.RagError) as error:
                    self.ask()
                self.assertEqual(error.exception.status, 502)

    def test_ollama_reports_insufficient_evidence_normally(self):
        self.use_ollama()
        self.urlopen.return_value = OllamaResponse({"sufficient": False, "answer": "", "citations": []})
        result = self.ask()
        self.assertEqual(result["answer"], rag.NO_EVIDENCE)
        self.assertEqual(result["sources"], [])

    def test_ollama_errors_identify_local_configuration_without_retrying(self):
        self.use_ollama()
        for failure, expected in [
            (HTTPError(self.generator.url, 404, "error", {}, io.BytesIO(b"test-secret")), "OLLAMA_MODEL"),
            (URLError("test-secret"), "OLLAMA_BASE_URL"),
        ]:
            with self.subTest(failure=type(failure).__name__):
                self.urlopen.reset_mock()
                self.urlopen.side_effect = failure
                with self.assertRaises(rag.RagError) as error:
                    self.ask()
                self.assertIn(expected, str(error.exception))
                self.assertNotIn("test-secret", str(error.exception))
                self.urlopen.assert_called_once()

    def test_provider_switch_has_independent_model_settings_and_validates_config(self):
        config = self.root / "providers.env"
        with patch.dict(rag.os.environ, {}, clear=True):
            config.write_text("RAG_PROVIDER=ollama\n")
            local = rag.AnswerModel(config)
            self.assertTrue(local.status()["ready"])  # No OpenRouter key needed for generation.
            self.assertEqual(local.model, rag.DEFAULT_OLLAMA_MODEL)
            config.write_text("OPENROUTER_API_KEY=test-secret\n")
            cloud = rag.AnswerModel(config)
            self.assertTrue(cloud.status()["ready"])
            self.assertEqual(cloud.model, rag.DEFAULT_MODEL)
            self.assertTrue(cloud.supports_images)
            for content, expected in [
                ("RAG_PROVIDER=unknown\n", "RAG_PROVIDER"),
                ("RAG_PROVIDER=ollama\nOLLAMA_BASE_URL=not-a-url\n", "OLLAMA_BASE_URL"),
                ("RAG_PROVIDER=ollama\nOLLAMA_MODEL=bad model\n", "OLLAMA_MODEL"),
            ]:
                config.write_text(content)
                invalid = rag.AnswerModel(config)
                self.assertIn(expected, invalid.error)
                with self.assertRaises(rag.RagError):
                    invalid.answer("pregunta", [])
        self.urlopen.assert_not_called()

    def test_wrong_folder_or_stale_revision_does_not_call_models(self):
        for folder, rev in ((str(self.root), self.index.revision), (str(self.folder), "old")):
            with self.assertRaises(rag.RagError) as error:
                self.service.ask("pregunta", folder, rev)
            self.assertEqual(error.exception.status, 409)
        self.embedding.embed_query.assert_not_called()
        self.urlopen.assert_not_called()

    def test_db_failure_precedes_embedding(self):
        self.db.rag_scope.side_effect = DatabaseError("No coincide la revisión")
        with self.assertRaises(DatabaseError):
            self.ask()
        self.embedding.embed_query.assert_not_called()
        self.urlopen.assert_not_called()

    def test_empty_collection_needs_no_credentials_or_calls(self):
        self.db.rag_scope.return_value = {"items": 0}
        self.generator.error = "No key"
        result = self.ask()
        self.assertFalse(result["sufficient"])
        self.assertEqual(result["examined"], 0)
        self.embedding.embed_query.assert_not_called()
        self.urlopen.assert_not_called()

    def test_index_change_during_generation_discards_answer(self):
        def changed(*args, **kwargs):
            self.index.revision = "revision-b"
            return Response()
        self.urlopen.side_effect = changed
        with self.assertRaises(rag.RagError) as error:
            self.ask()
        self.assertEqual(error.exception.status, 409)

    def test_inflight_duplicate_is_rejected(self):
        with self.service._busy:
            with self.assertRaises(rag.RagError) as error:
                self.ask()
        self.assertEqual(error.exception.status, 409)
        self.embedding.embed_query.assert_not_called()

    def test_missing_snapshot_image_stops_before_generation(self):
        (self.directory / "thumbs" / "00000.jpg").unlink()
        with self.assertRaises(rag.RagError):
            self.ask()
        self.urlopen.assert_not_called()

    def test_question_limits_before_network(self):
        for question in ("", None, [], "x" * 2001):
            with self.subTest(question_type=type(question)), self.assertRaises(rag.RagError):
                self.ask(question)
        self.embedding.embed_query.assert_not_called()

    def test_text_chunks_do_not_multiply_page_rank(self):
        row = self.db.rag_candidates.return_value["text"][0]
        duplicate = {**row, "orden": 1, "contenido": "Continuación"}
        selected = rag.select_sources({"text": [row, duplicate], "image": [row]})
        self.assertEqual(len(selected), 1)
        self.assertAlmostEqual(selected[0]["score"], 2 / 61)
        self.assertIn("Continuación", selected[0]["text"])

    def test_http_ask_and_source_scope(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), search.make_handler(self.embedding, self.index, self.service))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)

        def request(method, path, body=None):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
            try:
                connection.request(method, path, json.dumps(body) if body is not None else None,
                                   {"Content-Type": "application/json"})
                response = connection.getresponse()
                return response.status, response.read()
            finally:
                connection.close()

        payload = {"question": "¿Qué plan cuesta 99?", "folder": str(self.folder), "revision": self.index.revision}
        code, content = request("POST", "/ask", payload)
        self.assertEqual(code, 200, content)
        self.assertTrue(json.loads(content)["sufficient"])
        query = urlencode({"folder": str(self.folder), "revision": self.index.revision})
        self.assertEqual(request("GET", "/thumb/0?" + query)[0], 200)
        (self.directory / "index.json").write_text('{"revision":"updated-by-another-process"}')
        self.assertEqual(request("GET", "/thumb/0?" + query)[0], 409)
        (self.directory / "index.json").unlink()
        self.index.revision = "new-index"
        self.assertEqual(request("GET", "/thumb/0?" + query)[0], 409)
        with patch.object(search, "open_with_system") as opened:
            self.assertEqual(request("POST", "/open", {**payload, "id": 0})[0], 409)
            opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()

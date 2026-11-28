#!/usr/bin/env python3
"""Semantic search and multimodal RAG over photos and PDFs using OpenRouter.

Indexes remain on this computer, but images, PDF text and queries sent for
embedding leave it. An internet connection and OPENROUTER_API_KEY are required.

Usage:
  .venv/bin/python search.py                 # opens http://127.0.0.1:8765
  .venv/bin/python search.py --port 9000 --no-window
"""
from __future__ import annotations

import argparse
import base64
import functools
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import dotenv_values
from embedding_config import MODEL_ID, DIMENSIONS
from index_storage import IndexStorage
from vector_database import DatabaseError, VectorDatabase, revision
from rag import AnswerModel, RagError, RagService

HERE = Path(__file__).resolve().parent
ENV_FILE = HERE / ".env"
INDEXES = HERE / "indexes"
WEB = HERE / "web"
EMBEDDINGS_URL = "https://openrouter.ai/api/v1/embeddings"

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".gif", ".tif", ".tiff"}
PDF_EXT = {".pdf"}
IMAGE_SIDE = 1024   # images are downscaled to this before embedding (and for the UI)
PAGE_DPI = 110      # PDF pages are rendered at this resolution
CHUNK = 700         # characters per PDF text chunk
OVERLAP = 120       # overlap between consecutive chunks
SKIP_DIRS = {"node_modules", "__pycache__"}  # never indexed, like hidden folders (.git, .venv…)
CODE_BOOST = 5.0    # z-score bonus for a text chunk containing a code from the query verbatim


# ------------------------------------------------------------------ model


class Model:
    """Generate normalized vectors remotely, keeping the original model interface."""

    def __init__(self) -> None:
        file_key = dotenv_values(ENV_FILE).get("OPENROUTER_API_KEY")
        self._key = (file_key or os.environ.get("OPENROUTER_API_KEY", "")).strip()
        self.status = "ready" if self._key else "error"
        self.error = "" if self._key else "Add OPENROUTER_API_KEY to app/.env and restart the application."
        self.device = "OpenRouter"
        self.load_seconds = 0.0
        self._lock = threading.Lock()
        # Changing the filter re-runs the same query: don't embed it again.
        self.embed_query = functools.lru_cache(maxsize=256)(self._embed_query)

    def ready(self) -> bool:
        return self.status == "ready"

    def _embed(self, input_data, input_type: str):
        import numpy as np

        if not self._key:
            raise RuntimeError(self.error)
        payload = {"model": MODEL_ID, "input": input_data, "input_type": input_type,
                   "encoding_format": "float"}
        request = Request(EMBEDDINGS_URL, data=json.dumps(payload).encode("utf-8"),
                          headers={"Authorization": f"Bearer {self._key}",
                                   "Content-Type": "application/json"}, method="POST")
        try:
            with self._lock, urlopen(request, timeout=90) as response:
                data = json.load(response)
        except HTTPError as e:
            # Avoid printing provider responses: they may contain input or credentials.
            raise RuntimeError(f"El modelo de embeddings {MODEL_ID} devolvió HTTP {e.code} en OpenRouter. "
                               "Comprueba su disponibilidad, la clave y la cuota.") from None
        except (URLError, TimeoutError, OSError):
            raise RuntimeError("Could not reach OpenRouter. Check the internet connection and try again.") from None
        try:
            vector = np.asarray(data["data"][0]["embedding"], dtype=np.float32)
            if vector.shape != (DIMENSIONS,):
                raise RuntimeError(f"El modelo de embeddings no devolvió {DIMENSIONS} dimensiones. "
                                   "Revisa EMBEDDING_MODEL y EMBEDDING_DIMENSIONS; no se guardó el vector.")
            norm = np.linalg.norm(vector)
            if vector.ndim != 1 or not vector.size or not np.isfinite(vector).all() or not np.isfinite(norm) or norm == 0:
                raise ValueError("invalid vector")
            return vector / norm
        except (KeyError, IndexError, TypeError, ValueError):
            raise RuntimeError("OpenRouter returned an invalid embedding.") from None

    def embed_images(self, paths: list[str], batch: int = 8):
        import numpy as np

        vectors = []
        for path in paths:
            encoded = base64.b64encode(Path(path).read_bytes()).decode("ascii")
            image = [{"content": [{"type": "image_url", "image_url": {
                "url": f"data:image/jpeg;base64,{encoded}"}}]}]
            vectors.append(self._embed(image, "passage"))
        return np.stack(vectors)

    def embed_documents(self, texts: list[str], batch: int = 16):
        import numpy as np

        return np.stack([self._embed(text, "passage") for text in texts])

    def _embed_query(self, text: str):
        return self._embed(text, "query")


# ------------------------------------------------------------------ index


def index_dir(folder: Path) -> Path:
    return INDEXES / hashlib.sha1(str(folder).encode()).hexdigest()[:12]


def selected_folder(value) -> Path:
    """Validate an explicit selection; never interpret missing input as the cwd."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Selecciona una carpeta antes de pulsar Index.")
    folder = Path(value).expanduser()
    if not folder.is_absolute():
        raise ValueError("Introduce la ruta completa de la carpeta que quieres indexar.")
    folder = folder.resolve()
    if not folder.is_dir():
        raise ValueError("La carpeta seleccionada no existe.")
    return folder


def chunk_text(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text).strip()
    if len(text) <= CHUNK:
        return [text] if len(text) >= 25 else []
    chunks, i = [], 0
    while i < len(text):
        chunks.append(text[i : i + CHUNK])
        i += CHUNK - OVERLAP
    return chunks


def is_screenshot(name: str) -> bool:
    return name.lower().startswith(("screenshot", "screen shot", "captura"))


def find_files(folder: Path) -> list[Path]:
    """Images and PDFs under folder, skipping hidden files and folders (.git, .venv…) and SKIP_DIRS."""
    found = []
    def failed(error):
        raise error  # An unreadable subtree must not look like deleted documents.

    for root, dirs, names in os.walk(folder, onerror=failed):
        dirs[:] = [n for n in dirs if not n.startswith(".") and n not in SKIP_DIRS
                   and (Path(root) / n).resolve() != INDEXES.resolve()]
        found += [Path(root, n) for n in names
                  if not n.startswith(".") and Path(n).suffix.lower() in IMAGE_EXT | PDF_EXT]
    return sorted(found)


def settings() -> dict:
    """How vectors are made. A previous index is only reused if these match."""
    return {"model": MODEL_ID, "dimensions": DIMENSIONS,
            "image_side": IMAGE_SIDE, "page_dpi": PAGE_DPI, "chunk": CHUNK, "overlap": OVERLAP}


def fold(text: str) -> str:
    """Lowercase, without accents: for exact matching."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def codes(query: str) -> list[str]:
    """Words of the query that look like codes (invoice numbers, plates, IDs): 3+ characters, with a digit."""
    words = re.findall(r"[a-z0-9]+(?:[-/.][a-z0-9]+)*", fold(query))
    return [w for w in words if len(w) >= 3 and any(c.isdigit() for c in w)]


class Index:
    """An indexed folder: items (a photo or a PDF page) and their vectors.

    Each item has one or more vectors (rows): the image (photo, screenshot or
    rendered PDF page) and, for PDF pages, one per text chunk.
    """

    def __init__(self, database=None) -> None:
        self.database = database
        self.database_config_error = ""
        self.database_status = {"state": "pending" if database else "disabled"}
        self.lock = threading.RLock()
        self.folder: Path | None = None
        self.dir: Path | None = None
        self.items: list[dict] = []
        self.rows: list[dict] = []  # {"item": item id, "kind": "image"|"text", "text": chunk}
        self.folded: list[str] = []  # fold() of each row's text, for exact code matching
        self.vectors = None
        self.stats: dict = {}
        self.revision = ""
        self.progress: dict = {"active": False}

    # ---------------------------------------------------------- load

    def load(self, folder: Path) -> bool:
        import numpy as np

        d = index_dir(folder)
        if not (d / "vectors.npy").exists():
            return False
        data = json.loads((d / "index.json").read_text(encoding="utf-8"))
        if data.get("settings") != settings():
            return False  # Never search an index made with another model or settings.
        vectors = np.load(d / "vectors.npy", allow_pickle=False)
        if vectors.ndim != 2 or len(vectors) != len(data["rows"]):
            raise ValueError("El índice local tiene filas y vectores incompatibles.")
        if len(vectors) and vectors.shape[1] != DIMENSIONS:
            raise ValueError("Las dimensiones del índice no coinciden. Vuelve a indexar la carpeta.")
        with self.lock:
            self.folder, self.dir = folder, d
            self.items, self.rows = data["items"], data["rows"]
            self.folded = [fold(r.get("text", "")) for r in self.rows]
            self.stats = data.get("stats", {})
            self.vectors = vectors
            self.revision = revision(data, vectors)
        return True

    def sync_existing(self, folder):
        """Recover/import a completed index without calling the embedding model."""
        import numpy as np

        storage = IndexStorage(index_dir(folder))
        with storage.lock(), self.lock:
            storage.recover(self.database)
            if not self.load(folder):
                return False
            if self.database:
                data = json.loads((self.dir / "index.json").read_text(encoding="utf-8"))
                result = self.database.sync(data, np.load(self.dir / "vectors.npy", allow_pickle=False), self.dir)
                self.database_status = {"state": "synced", "folder": str(folder), **result}
        return True

    @staticmethod
    def previous(d: Path) -> dict:
        """The last index of this folder, by file: {(rel, size, mtime): [(item, [(row, vector)])]}.

        Re-indexing reuses the vectors of files that haven't changed.
        """
        import numpy as np

        try:
            data = json.loads((d / "index.json").read_text(encoding="utf-8"))
            vectors = np.load(d / "vectors.npy")
        except (OSError, ValueError):
            return {}
        if data.get("settings") != settings():
            return {}
        rows_of: dict[int, list] = {}
        for row, vector in zip(data["rows"], vectors):
            rows_of.setdefault(row["item"], []).append((row, vector))
        old: dict[tuple, list] = {}
        for k, it in enumerate(data["items"]):
            if "mtime" in it:
                old.setdefault((it["rel"], it["size"], it["mtime"]), []).append((it, rows_of.get(k, [])))
        return old

    def summary(self) -> dict | None:
        if self.folder is None:
            return None
        return {"folder": str(self.folder), "name": self.folder.name, "stats": self.stats,
                "revision": self.revision}

    # ---------------------------------------------------------- build

    def build(self, folder: Path, model: Model) -> None:
        storage = IndexStorage(index_dir(folder))
        self.progress = {"active": True, "phase": "Checking storage", "folder": str(folder)}
        try:
            with storage.lock():
                if self.database_config_error:
                    raise DatabaseError(self.database_config_error)
                with self.lock:
                    storage.recover(self.database)
                if self.database:
                    self.database.current_revision(folder)  # Fail before spending embedding quota.
                self._build(folder, model, storage)
        except Exception as e:
            traceback.print_exc()
            if self.database:
                self.database_status = {"state": "error", "error": str(e)}
            self.progress.update(active=False, phase="Error", error=f"{type(e).__name__}: {e}")

    def _build(self, folder: Path, model: Model, storage: IndexStorage) -> None:
        import numpy as np
        import pymupdf
        from PIL import Image, ImageOps

        try:
            from pillow_heif import register_heif_opener

            register_heif_opener()
        except ImportError:
            pass

        t0 = time.perf_counter()
        p = self.progress = {
            "active": True, "phase": "Finding files", "done": 0, "total": 0, "current": "",
            "folder": str(folder), "files": 0,
            "images": 0, "pdfs": 0, "pages": 0, "started": time.time(), "error": "",
        }
        try:
            d = index_dir(folder)
            old = self.previous(d)
            staged = storage.prepare()
            thumbs = staged / "thumbs"
            files = find_files(folder)
            stamps = {f: (f.stat().st_size, f.stat().st_mtime_ns) for f in files}
            p["files"] = len(files)
            images = [f for f in files if f.suffix.lower() in IMAGE_EXT]
            pdfs = [f for f in files if f.suffix.lower() in PDF_EXT]
            total_pages = 0
            for f in pdfs:
                try:
                    with pymupdf.open(f) as doc:
                        total_pages += doc.page_count
                except Exception:
                    pass
            p.update(phase="Preparing", total=len(images) + total_pages)

            items: list[dict] = []
            pending_images: list[tuple[int, str]] = []  # (item id, path of the downscaled copy)
            pending_texts: list[tuple[int, str]] = []   # (item id, text chunk)

            reused_rows: list[dict] = []
            reused_vectors: list = []

            def rel(f: Path) -> str:
                return str(f.relative_to(folder))

            def stamp(f: Path) -> dict:
                size, mtime = stamps[f]
                return {"size": size, "mtime": mtime}

            def reuse(f: Path, s: dict) -> int:
                """Takes the items of an unchanged file from the previous index. Returns how many."""
                prev = old.get((rel(f), s["size"], s["mtime"]), [])
                if not all((d / "thumbs" / it["thumb"]).exists() for it, _ in prev):
                    return 0
                for it, its_rows in prev:
                    k = len(items)
                    shutil.copyfile(d / "thumbs" / it["thumb"], thumbs / f"{k:05d}.jpg")
                    items.append({**it, "path": str(f), "thumb": f"{k:05d}.jpg"})
                    for row, vector in its_rows:
                        reused_rows.append({**row, "item": k})
                        reused_vectors.append(vector)
                return len(prev)

            for f in images:
                p["current"] = rel(f)
                s = stamp(f)
                if reuse(f, s):
                    p["images"] += 1
                    continue
                k = len(items)
                copy = thumbs / f"{k:05d}.jpg"
                try:
                    with Image.open(f) as im:
                        im = ImageOps.exif_transpose(im).convert("RGB")
                        width, height = im.size
                        im.thumbnail((IMAGE_SIDE, IMAGE_SIDE))
                        im.save(copy, "JPEG", quality=86)
                except Exception:
                    raise RuntimeError(f"No se pudo preparar la imagen: {rel(f)}. Se conserva el índice anterior.") from None
                items.append({"type": "screenshot" if is_screenshot(f.name) else "photo",
                              "path": str(f), "rel": rel(f), "name": f.name,
                              "thumb": copy.name, "width": width, "height": height, **s})
                pending_images.append((k, str(copy)))
                p["images"] += 1

            for f in pdfs:
                p["current"] = rel(f)
                s = stamp(f)
                pages = reuse(f, s)
                if pages:
                    p["pdfs"] += 1
                    p["pages"] += pages
                    continue
                try:
                    doc = pymupdf.open(f)
                except Exception:
                    raise RuntimeError(f"No se pudo abrir el PDF: {rel(f)}. Se conserva el índice anterior.") from None
                p["pdfs"] += 1
                with doc:
                    if doc.needs_pass:
                        raise RuntimeError(f"El PDF necesita contraseña: {rel(f)}. Se conserva el índice anterior.")
                    for n, page in enumerate(doc, start=1):
                        k = len(items)
                        copy = thumbs / f"{k:05d}.jpg"
                        pix = page.get_pixmap(dpi=PAGE_DPI)
                        Image.frombytes("RGB", (pix.width, pix.height), pix.samples).save(copy, "JPEG", quality=86)
                        text = page.get_text()
                        items.append({"type": "pdf", "path": str(f), "rel": rel(f), "name": f.name,
                                      "page": n, "pages": doc.page_count, "thumb": copy.name,
                                      "width": pix.width, "height": pix.height,
                                      "has_text": len(text.strip()) > 25, **s})
                        pending_images.append((k, str(copy)))
                        for chunk in chunk_text(text):
                            pending_texts.append((k, chunk))
                        p["pages"] += 1

            # Vectors: first every image (photos, screenshots, PDF pages), then the PDF text.
            p.update(phase="Reading images", done=0, total=len(pending_images) + len(pending_texts))
            rows, blocks = [], []
            batch = 1  # One remote request at a time, so progress stays visible.
            for i in range(0, len(pending_images), batch):
                part = pending_images[i : i + batch]
                p["current"] = items[part[0][0]]["rel"]
                blocks.append(model.embed_images([path for _, path in part], batch))
                rows += [{"item": k, "kind": "image"} for k, _ in part]
                p["done"] += len(part)

            p["phase"] = "Reading PDF text"
            batch = 1
            for i in range(0, len(pending_texts), batch):
                part = pending_texts[i : i + batch]
                p["current"] = items[part[0][0]]["rel"]
                blocks.append(model.embed_documents([t for _, t in part], batch))
                rows += [{"item": k, "kind": "text", "text": t} for k, t in part]
                p["done"] += len(part)

            if reused_vectors:
                blocks.append(np.array(reused_vectors))
                rows += reused_rows
            vectors = np.vstack(blocks).astype("float32") if blocks else np.empty((0, 0), dtype="float32")
            peak = peak_ram_bytes()
            stats = {
                "date": time.strftime("%Y-%m-%d %H:%M"),
                "photos": sum(it["type"] == "photo" for it in items),
                "screenshots": sum(it["type"] == "screenshot" for it in items),
                "pdfs": p["pdfs"], "pages": p["pages"],
                "text_chunks": sum(r["kind"] == "text" for r in rows),
                "reused": len(items) - len(pending_images),
                "vectors": int(vectors.shape[0]), "dimensions": int(vectors.shape[1]),
                "seconds": round(time.perf_counter() - t0, 1), "device": model.device,
                "peak_ram_gb": round(peak / 1e9, 1) if peak else None,
                "machine": machine(),
            }
            if files != find_files(folder) or any(
                (f.stat().st_size, f.stat().st_mtime_ns) != stamps[f] for f in files
            ):
                raise RuntimeError("La carpeta cambió durante la indexación. Repite la actualización.")
            data = {"folder": str(folder), "settings": settings(), "items": items, "rows": rows, "stats": stats}
            data["revision"] = revision(data, vectors)
            p["phase"] = "Saving local index and PostgreSQL" if self.database else "Saving local index"
            np.save(staged / "vectors.npy", vectors)
            (staged / "index.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            with self.lock:
                result = storage.publish(data, vectors, self.database)
                self.load(folder)
                if result:
                    self.database_status = {"state": "synced", "folder": str(folder), **result}
            try:
                last = INDEXES / "last.txt"
                last.with_suffix(".tmp").write_text(str(folder), encoding="utf-8")
                last.with_suffix(".tmp").replace(last)
            except OSError:
                print("Índice guardado; no se pudo recordar la última carpeta.", file=sys.stderr)
            p.update(phase="Done", active=False, current="", done=p["total"])
            print(json.dumps(stats, ensure_ascii=False, indent=1))
        except Exception as e:
            traceback.print_exc()
            if self.database:
                self.database_status = {"state": "error", "error": str(e)}
            p.update(active=False, phase="Error", error=f"{type(e).__name__}: {e}")
        finally:
            if not storage.journal.exists():
                shutil.rmtree(storage.pending, ignore_errors=True)

    # ---------------------------------------------------------- search

    def rank(self, q, n: int, kind: str = "all", exclude: int | None = None, text: str = "") -> list[dict]:
        """Ranks items by similarity to the query vector q.

        Text↔text and text↔image similarities live on different scales (the
        "modality gap"), so each modality is standardised on its own (z-score)
        before mixing them. Each item keeps its best-scoring row.

        Embeddings are vague about exact codes (invoice numbers, plates, IDs), so
        text chunks containing a code from the query `text` verbatim get CODE_BOOST.
        """
        import numpy as np

        if not self.rows:
            return []
        sims = self.vectors @ q.reshape(-1)
        is_text = np.array([r["kind"] == "text" for r in self.rows])
        z = np.empty_like(sims)
        for mask in (is_text, ~is_text):
            if mask.any():
                v = sims[mask]
                z[mask] = (v - v.mean()) / (v.std() + 1e-6)
        for code in codes(text):
            pattern = re.compile(rf"(?<![a-z0-9]){re.escape(code)}(?![a-z0-9])")
            hits = [i for i, t in enumerate(self.folded) if t and pattern.search(t)]
            # A code found nearly everywhere ("2026") is a year or a date, not an identifier.
            if len(hits) <= max(3, int(is_text.sum()) // 20):
                z[hits] += CODE_BOOST

        best: dict[int, tuple[float, int]] = {}
        best_text: dict[int, int] = {}  # most similar text chunk of each page, for the snippet
        for i, r in enumerate(self.rows):
            it = r["item"]
            if it == exclude:
                continue
            if it not in best or z[i] > best[it][0]:
                best[it] = (float(z[i]), i)
            if r["kind"] == "text" and (it not in best_text or sims[i] > sims[best_text[it]]):
                best_text[it] = i

        def keep(it: int) -> bool:
            return kind == "all" or self.items[it]["type"] == kind

        order = sorted((it for it in best if keep(it)), key=lambda it: -best[it][0])[:n]
        out = []
        for it in order:
            score, row = best[it]
            out.append({
                "id": it, **{k: v for k, v in self.items[it].items() if k != "path"},
                "matched_by": self.rows[row]["kind"], "z": round(score, 2),
                "snippet": self.rows[best_text[it]]["text"] if it in best_text else "",
                "similarity": round(float(sims[row]), 3),
            })
        return out

    def image_vector(self, item: int):
        for i, r in enumerate(self.rows):
            if r["item"] == item and r["kind"] == "image":
                return self.vectors[i]
        raise KeyError(item)


# ------------------------------------------------------------------ system helpers


def peak_ram_bytes() -> int:
    try:
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024  # Linux reports KB
    except ImportError:  # Windows
        return 0


def machine() -> str:
    if sys.platform == "darwin":
        try:
            chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
            ram = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
            return f"{chip} · {ram / 2**30:.0f} GB"
        except (OSError, ValueError):
            pass
    import platform

    return f"{platform.system()} {platform.machine()} · {platform.processor() or ''}".strip(" ·")


def open_with_system(path: str, reveal: bool = False) -> None:
    """Opens a file with its default app, or reveals it in the file manager."""
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", path] if reveal else ["open", path])
    elif sys.platform == "win32":
        if reveal:
            subprocess.run(["explorer", "/select,", path])
        else:
            os.startfile(path)  # type: ignore[attr-defined]
    else:
        subprocess.run(["xdg-open", str(Path(path).parent) if reveal else path])


_net = {"t": 0.0, "ok": False}


def online() -> bool:
    """Only for the badge in the corner: is there a connection right now?"""
    if time.time() - _net["t"] > 3:
        try:
            socket.create_connection(("1.1.1.1", 53), timeout=0.8).close()
            _net["ok"] = True
        except OSError:
            _net["ok"] = False
        _net["t"] = time.time()
    return _net["ok"]


class NoDialog(Exception):
    """No native folder picker available: the web UI asks for the path instead."""


def pick_folder() -> str | None:
    """Native folder picker. Tk must run on a main thread, not an HTTP worker."""
    if sys.platform == "darwin":
        r = subprocess.run(
            ["osascript", "-e", 'POSIX path of (choose folder with prompt "Choose the folder to index")'],
            capture_output=True, text=True,
        )
        return r.stdout.strip() or None
    try:
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(HERE / "folder_picker.py")],
            capture_output=True, text=True, encoding="utf-8", check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        folder = json.loads(r.stdout)
        if folder is not None and not isinstance(folder, str):
            raise ValueError("Invalid folder picker response")
        return folder
    except (OSError, subprocess.CalledProcessError, ValueError) as e:
        raise NoDialog(str(e))


# ------------------------------------------------------------------ HTTP server


def make_handler(model: Model, index: Index, rag=None):
    index_start_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, data, code=200):
            body = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path, content_type: str):
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store" if path == WEB / "index.html" else "max-age=3600")
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> bytes:
            return self.rfile.read(int(self.headers.get("Content-Length", 0)))

        def _source_scope(self, data):
            if "revision" in data or "folder" in data:
                if data.get("revision") != index.revision or data.get("folder") != str(index.folder):
                    raise RagError("Esta fuente pertenece a otra revisión o carpeta. Vuelve a preguntar.", 409)
                disk_revision = IndexStorage._revision(index.dir)
                if disk_revision and disk_revision != index.revision:
                    raise RagError("Otra ejecución ha actualizado esta carpeta. Vuelve a cargar su índice.", 409)

        def _can_search(self) -> bool:
            if not model.ready():
                self._json({"error": model.error or "The model is not ready"}, 503)
                return False
            if index.vectors is None:
                self._json({"error": "Pick and index a folder first"}, 409)
                return False
            return True

        def _local(self) -> bool:
            """Only this app's own page may call the API.

            Binding to 127.0.0.1 keeps other machines out, but not other websites open in
            the same browser: they could POST /index or /open, or read results through DNS
            rebinding. Those requests carry a foreign Host or Origin header.
            """
            port = self.server.server_address[1]
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            if host in (f"127.0.0.1:{port}", f"localhost:{port}") and origin in (None, f"http://{host}"):
                return True
            self._json({"error": "forbidden"}, 403)
            return False

        def do_GET(self):
            with index.lock:
                return self._get()

        def _get(self):
            if not self._local():
                return
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/":
                    return self._file(WEB / "index.html", "text/html; charset=utf-8")
                if u.path == "/status":
                    pr = dict(index.progress)
                    if pr.get("started"):
                        pr["seconds"] = round(time.time() - pr["started"], 1)
                    return self._json({
                        "model": model.status, "model_error": model.error, "device": model.device,
                        "embedding_model": MODEL_ID, "embedding_dimensions": DIMENSIONS,
                        "online": online(), "index": index.summary(), "progress": pr,
                        "database": index.database_status,
                        "rag": rag.answer_model.status() if rag else None,
                    })
                if u.path.startswith("/thumb/"):
                    if "revision" in q or "folder" in q:
                        if index.dir is None:
                            raise RagError("No hay una carpeta indexada cargada.", 409)
                        with IndexStorage(index.dir).lock():
                            self._source_scope(q)
                            it = index.items[int(u.path.rsplit("/", 1)[1])]
                            return self._file(index.dir / "thumbs" / it["thumb"], "image/jpeg")
                    it = index.items[int(u.path.rsplit("/", 1)[1])]
                    return self._file(index.dir / "thumbs" / it["thumb"], "image/jpeg")
                if u.path.startswith("/file/"):
                    self._source_scope(q)
                    it = index.items[int(u.path.rsplit("/", 1)[1])]
                    if it["type"] == "pdf":
                        return self._file(Path(it["path"]), "application/pdf")
                    return self._file(index.dir / "thumbs" / it["thumb"], "image/jpeg")
                if u.path == "/search":
                    if not self._can_search():
                        return
                    if not index.rows:
                        return self._json({"ms": 0, "results": []})
                    t0 = time.perf_counter()
                    v = model.embed_query(q.get("q", ""))
                    res = index.rank(v, int(q.get("n", 24)), q.get("type", "all"), text=q.get("q", ""))
                    return self._json({"ms": round((time.perf_counter() - t0) * 1000), "results": res})
                if u.path == "/similar":
                    if not self._can_search():
                        return
                    t0 = time.perf_counter()
                    it = int(q["id"])
                    res = index.rank(index.image_vector(it), int(q.get("n", 24)), q.get("type", "all"), exclude=it)
                    return self._json({"ms": round((time.perf_counter() - t0) * 1000), "results": res})
                self._json({"error": "not found"}, 404)
            except (KeyError, IndexError, ValueError) as e:
                self._json({"error": str(e)}, 400)
            except RagError as e:
                self._json({"error": str(e)}, e.status)
            except RuntimeError as e:
                self._json({"error": str(e)}, 503)

        def do_POST(self):
            if not self._local():
                return
            u = urlparse(self.path)
            try:
                if u.path == "/ask":
                    if rag is None:
                        raise RagError("El servicio de preguntas no está configurado.")
                    if int(self.headers.get("Content-Length", 0)) > 16384:
                        raise RagError("La pregunta supera el tamaño permitido.", 413)
                    data = json.loads(self._body() or b"{}")
                    if not isinstance(data, dict):
                        raise RagError("La pregunta debe enviarse como un objeto JSON.", 400)
                    return self._json(rag.ask(data.get("question"), data.get("folder"), data.get("revision")))
                if u.path == "/pick-folder":
                    try:
                        return self._json({"folder": pick_folder()})
                    except NoDialog:
                        return self._json({"manual": True})
                if u.path == "/folder-info":
                    data = json.loads(self._body() or b"{}")
                    folder = selected_folder(data.get("folder"))
                    files = find_files(folder)
                    return self._json({
                        "folder": str(folder), "name": folder.name or str(folder), "files": len(files),
                        "images": sum(f.suffix.lower() in IMAGE_EXT for f in files),
                        "pdfs": sum(f.suffix.lower() in PDF_EXT for f in files),
                    })
                if u.path == "/index":
                    data = json.loads(self._body() or b"{}")
                    folder = selected_folder(data.get("folder"))
                    with index_start_lock:
                        if index.progress.get("active"):
                            return self._json({"error": "Already indexing"}, 409)
                        if not data.get("rebuild") and index.sync_existing(folder):
                            (INDEXES / "last.txt").write_text(str(folder), encoding="utf-8")
                            return self._json({"ok": True, "already_indexed": True, "folder": str(folder)})
                        if not model.ready():
                            return self._json({"error": model.error or "The model is not ready"}, 503)
                        # Reserve the job before starting its worker to prevent double clicks
                        # or another browser tab from starting a second build at the same time.
                        index.progress = {"active": True, "phase": "Finding files", "folder": str(folder)}
                        threading.Thread(target=index.build, args=(folder, model), daemon=True).start()
                    return self._json({"ok": True, "folder": str(folder)})
                if u.path == "/search-image":
                    if not self._can_search():
                        return
                    import tempfile

                    from PIL import Image, ImageOps

                    t0 = time.perf_counter()
                    with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as f:
                        f.write(self._body())
                    jpg = f.name + ".jpg"
                    try:
                        with Image.open(f.name) as im:
                            im = ImageOps.exif_transpose(im).convert("RGB")
                            im.thumbnail((IMAGE_SIDE, IMAGE_SIDE))
                            im.save(jpg, "JPEG", quality=88)
                        v = model.embed_images([jpg])[0]
                    finally:  # also when the upload isn't an image
                        for tmp in (f.name, jpg):
                            if os.path.exists(tmp):
                                os.unlink(tmp)
                    with index.lock:
                        res = index.rank(v, 24, parse_qs(u.query).get("type", ["all"])[0])
                    return self._json({"ms": round((time.perf_counter() - t0) * 1000), "results": res})
                if u.path in ("/open", "/reveal"):
                    data = json.loads(self._body())
                    with index.lock:
                        self._source_scope(data)
                        it = index.items[int(data["id"])]
                        if "revision" in data and u.path == "/open":
                            try:
                                stat = Path(it["path"]).stat()
                            except OSError:
                                raise RagError("El original ya no está disponible. Se conserva la vista indexada.", 409) from None
                            if (stat.st_size, stat.st_mtime_ns) != (it["size"], it["mtime"]):
                                raise RagError("El original ha cambiado desde la indexación. Vuelve a indexarlo.", 409)
                        open_with_system(it["path"], reveal=u.path == "/reveal")
                    return self._json({"ok": True})
                self._json({"error": "not found"}, 404)
            except ValueError as e:
                self._json({"error": str(e)}, 400)
            except RagError as e:
                self._json({"error": str(e)}, e.status)
            except DatabaseError as e:
                index.database_status = {"state": "error", "error": str(e)}
                self._json({"error": str(e)}, 503)
            except RuntimeError as e:
                self._json({"error": str(e)}, 503)
            except Exception as e:
                traceback.print_exc()
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    return Handler


def browser_profile_dir() -> Path:
    """Keep the disposable browser profile in the user's local cache, not the project."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "EricBusquedaSemantica" / "chrome-app"


def open_window(url: str) -> None:
    """Opens the UI as an app window (Chrome/Edge --app mode) or in the default browser."""
    import shutil
    import webbrowser

    if os.environ.get("ERIC_SEARCH_DEFAULT_BROWSER") == "1":
        webbrowser.open(url)
        return

    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chromium-browser") or "",
    ]
    for c in candidates:
        if c and Path(c).exists():
            subprocess.Popen([c, f"--app={url}", "--window-size=1440,900", f"--user-data-dir={browser_profile_dir()}"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    webbrowser.open(url)


def main() -> None:
    ap = argparse.ArgumentParser(description="Semantic search over photos and PDFs using OpenRouter embeddings.")
    ap.add_argument("--port", type=int, default=8765, help="port for the local web UI (default 8765)")
    ap.add_argument("--no-window", action="store_true", help="only start the server, don't open a window")
    args = ap.parse_args()

    INDEXES.mkdir(exist_ok=True)
    model = Model()
    database = None
    config_error = ""
    try:
        database = VectorDatabase.from_env(ENV_FILE)
        if database:
            database.initialize()
    except DatabaseError as e:
        config_error = str(e)
        print(config_error, file=sys.stderr)
    index = Index(database)
    if config_error:
        index.database_config_error = config_error if database is None else ""
        index.database_status = {"state": "error", "error": config_error}
    last = INDEXES / "last.txt"
    if last.exists():
        folder = Path(last.read_text(encoding="utf-8").strip())
        try:
            index.sync_existing(folder)
        except (RuntimeError, OSError, ValueError) as e:
            # Recovery restores the previous local snapshot even if PostgreSQL is offline.
            index.database_status = {"state": "error", "error": str(e)}
            print(f"PostgreSQL: {e}", file=sys.stderr)
            index.load(folder)

    # Bound to 127.0.0.1 only: not reachable from other machines on the network.
    rag = RagService(model, index, settings(), AnswerModel(ENV_FILE))
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(model, index, rag))
    url = f"http://127.0.0.1:{args.port}"
    print(f"OpenRouter Semantic Search running at {url}  (Ctrl+C to stop)", flush=True)
    if not args.no_window:
        open_window(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

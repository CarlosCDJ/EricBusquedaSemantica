"""Independent PostgreSQL mirror. No embedding API calls or Extracto dependencies."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import numpy as np
import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from dotenv import dotenv_values
from embedding_config import DIMENSIONS, MODEL_ID

DATABASE_NAME = "eric_busqueda_semantica"
MIGRATION = Path(__file__).parent / "database" / "001_phase1.sql"
DIMENSIONS_MIGRATION = MIGRATION.with_name("002_embedding_dimensions.sql")


class DatabaseError(RuntimeError):
    pass


def folder_key(folder):
    return os.path.normcase(str(Path(folder).resolve()))


def folder_id(folder):
    return uuid5(NAMESPACE_URL, "eric-search:" + folder_key(folder))


def element_id(folder, relative, page=0):
    return uuid5(folder_id(folder), json.dumps([os.path.normcase(relative), page]))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def revision(data, vectors):
    """Statistics such as indexing time are not a new version of the content."""
    h = hashlib.sha256()
    h.update(digest({k: data[k] for k in ("folder", "settings", "items", "rows")}).encode())
    h.update(np.asarray(vectors, dtype="<f4").tobytes())
    return h.hexdigest()


def vector_literal(vector):
    # float32 -> Python float -> decimal -> pgvector float32 is lossless.
    return "[" + ",".join(str(float(x)) for x in vector) + "]"


class VectorDatabase:
    def __init__(self, connection):
        try:
            config = conninfo_to_dict(connection)
        except psycopg.Error:
            raise DatabaseError("DATABASE_URL no es una conexión PostgreSQL válida.") from None
        if config.get("dbname") != DATABASE_NAME:
            raise DatabaseError(f"DATABASE_URL debe apuntar exclusivamente a {DATABASE_NAME}.")
        self._connection = connection

    @classmethod
    def from_env(cls, file):
        connection = (dotenv_values(file).get("DATABASE_URL") or os.environ.get("DATABASE_URL", "")).strip()
        return cls(connection) if connection else None

    @contextmanager
    def connect(self):
        try:
            with psycopg.connect(self._connection, connect_timeout=5, row_factory=dict_row,
                                 options="-c search_path=public -c lock_timeout=10000",
                                 application_name="EricBusquedaSemantica") as conn:
                if conn.info.dbname != DATABASE_NAME:
                    raise DatabaseError("La conexión no corresponde a la base de este proyecto.")
                yield conn
        except psycopg.Error as exc:
            # Never include libpq messages, DSNs, SQL parameters or document contents.
            code = f" (SQLSTATE {exc.sqlstate})" if exc.sqlstate else ""
            raise DatabaseError("No se pudo completar la operación en PostgreSQL" + code
                                + ". Comprueba el servicio y DATABASE_URL en app/.env.") from None

    def initialize(self, create=False):
        if create:
            admin = make_conninfo(self._connection, dbname="postgres")
            try:
                with psycopg.connect(admin, autocommit=True, connect_timeout=5) as conn:
                    if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s",
                                        (DATABASE_NAME,)).fetchone():
                        conn.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(
                            psycopg.sql.Identifier(DATABASE_NAME)))
            except psycopg.Error:
                raise DatabaseError("No se pudo crear la base independiente. Revisa permisos y conexión.") from None
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(793841026)")
            conn.execute(MIGRATION.read_text(encoding="utf-8"))
            conn.execute(DIMENSIONS_MIGRATION.read_text(encoding="utf-8"))

    def current_revision(self, folder):
        with self.connect() as conn:
            row = conn.execute("SELECT revision FROM carpetas WHERE id = %s",
                               (folder_id(folder),)).fetchone()
            return row["revision"] if row else None

    def validate(self, data, vectors):
        if (data["settings"].get("model") != MODEL_ID
                or data["settings"].get("dimensions") != DIMENSIONS):
            raise DatabaseError("El índice no utiliza el modelo y las dimensiones de embeddings configurados.")
        if vectors.ndim != 2 or len(vectors) != len(data["rows"]):
            raise DatabaseError("El índice contiene filas y vectores que no se corresponden.")
        if len(vectors) and (vectors.shape[1] != DIMENSIONS or not np.isfinite(vectors).all()
                             or (np.linalg.norm(vectors, axis=1) == 0).any()):
            raise DatabaseError(f"Se requieren vectores válidos de {DIMENSIONS} dimensiones.")
        for row in data["rows"]:
            if not 0 <= row["item"] < len(data["items"]) or row["kind"] not in ("image", "text"):
                raise DatabaseError("El índice contiene referencias o modalidades inválidas.")
        identities = [(os.path.normcase(it["rel"]), it.get("page", 0)) for it in data["items"]]
        if len(set(identities)) != len(identities):
            raise DatabaseError("El índice contiene elementos duplicados.")
        image_counts = [0] * len(data["items"])
        for row in data["rows"]:
            if row["kind"] == "image":
                image_counts[row["item"]] += 1
        if any(count != 1 for count in image_counts):
            raise DatabaseError("Cada elemento debe tener exactamente un vector de imagen.")

    @contextmanager
    def transaction(self, data, vectors, directory):
        """The caller publishes local files inside this transaction; failures roll back."""
        self.validate(data, vectors)
        with self.connect() as conn:
            result = self._sync(conn, data, vectors, directory)
            yield result

    def sync(self, data, vectors, directory):
        with self.transaction(data, vectors, directory) as result:
            return result

    def _sync(self, conn, data, vectors, directory):
        key, fid = folder_key(data["folder"]), folder_id(data["folder"])
        rev = revision(data, vectors)
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))
        current = conn.execute("SELECT revision FROM carpetas WHERE id = %s", (fid,)).fetchone()
        counts = {"database": DATABASE_NAME, "items": len(data["items"]), "vectors": len(vectors),
                  "revision": rev, "unchanged": bool(current and current["revision"] == rev)}
        if counts["unchanged"]:
            return counts
        conn.execute("""
            INSERT INTO carpetas (id, ruta, modelo, dimensiones, configuracion, revision, estadisticas)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET ruta=EXCLUDED.ruta, modelo=EXCLUDED.modelo,
                dimensiones=EXCLUDED.dimensiones, configuracion=EXCLUDED.configuracion,
                revision=EXCLUDED.revision, estadisticas=EXCLUDED.estadisticas, actualizado_en=now()
            """, (fid, key, data["settings"]["model"], DIMENSIONS, Jsonb(data["settings"]),
                  rev, Jsonb(data.get("stats", {}))))
        previous = {r["id"]: r["huella"] for r in conn.execute(
            "SELECT id, huella FROM elementos WHERE carpeta_id = %s", (fid,))}
        rows_of = {}
        for row, vector in zip(data["rows"], vectors):
            rows_of.setdefault(row["item"], []).append((row, vector))
        ids = []
        for i, item in enumerate(data["items"]):
            relative, page = os.path.normcase(item["rel"]), item.get("page", 0)
            eid = element_id(data["folder"], relative, page)
            ids.append(eid)
            parts = rows_of.get(i, [])
            h = hashlib.sha256(digest({"item": item, "settings": data["settings"]}).encode())
            for row, vector in parts:
                h.update(digest({k: v for k, v in row.items() if k != "item"}).encode())
                h.update(np.asarray(vector, dtype="<f4").tobytes())
            fingerprint = h.hexdigest()
            if previous.get(eid) == fingerprint:
                continue
            conn.execute("""
                INSERT INTO elementos
                    (id, carpeta_id, ruta_relativa, archivo, pagina, tipo, miniatura, huella, metadatos)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET archivo=EXCLUDED.archivo, tipo=EXCLUDED.tipo,
                    miniatura=EXCLUDED.miniatura, huella=EXCLUDED.huella, metadatos=EXCLUDED.metadatos
                """, (eid, fid, relative, item["path"], page, item["type"],
                      str(Path(directory).resolve() / "thumbs" / item["thumb"]), fingerprint, Jsonb(item)))
            conn.execute("DELETE FROM embeddings WHERE elemento_id = %s", (eid,))
            ordinal = {"image": 0, "text": 0}
            values = []
            for row, vector in parts:
                kind = row["kind"]
                order = ordinal[kind]
                ordinal[kind] += 1
                values.append((uuid5(eid, f"{kind}:{order}"), eid, kind, order,
                               row.get("text", ""), vector_literal(vector)))
            with conn.cursor() as cursor:
                cursor.executemany("""
                    INSERT INTO embeddings (id, elemento_id, modalidad, orden, contenido, vector)
                    VALUES (%s, %s, %s, %s, %s, %s::vector)
                    """, values)
        conn.execute("DELETE FROM elementos WHERE carpeta_id = %s AND NOT (id = ANY(%s::uuid[]))",
                     (fid, ids))
        return counts

    def nearest(self, folder, vector, settings, limit=24):
        """Exact cosine candidates, folder-scoped; no generative answer in phase 1."""
        q = np.asarray(vector, dtype=np.float32)
        if q.shape != (DIMENSIONS,) or not np.isfinite(q).all() or np.linalg.norm(q) == 0:
            raise ValueError(f"La consulta necesita un vector válido de {DIMENSIONS} dimensiones.")
        with self.connect() as conn:
            return conn.execute("""
                SELECT e.archivo, e.pagina, e.tipo, e.miniatura, b.modalidad, b.orden, b.contenido,
                       1 - (b.vector <=> %s::vector) AS similitud
                FROM embeddings b JOIN elementos e ON e.id = b.elemento_id
                JOIN carpetas c ON c.id = e.carpeta_id
                WHERE c.id = %s AND c.configuracion = %s AND c.dimensiones = %s
                ORDER BY b.vector <=> %s::vector, b.id LIMIT %s
                """, (vector_literal(q), folder_id(folder), Jsonb(settings), DIMENSIONS,
                      vector_literal(q), max(1, min(int(limit), 100)))).fetchall()

    @staticmethod
    def _rag_scope(conn, folder, settings, expected_revision):
        row = conn.execute("""
            SELECT c.revision, (SELECT count(*) FROM elementos e WHERE e.carpeta_id=c.id) AS items
            FROM carpetas c WHERE c.id=%s AND c.configuracion=%s AND c.dimensiones=%s
            """, (folder_id(folder), Jsonb(settings), DIMENSIONS)).fetchone()
        if row is None or row["revision"] != expected_revision:
            raise DatabaseError("El índice local y PostgreSQL no coinciden. Vuelve a indexar esta carpeta.")
        return row

    def rag_scope(self, folder, settings, expected_revision):
        """Check availability and the exact snapshot before making any model request."""
        with self.connect() as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            return self._rag_scope(conn, folder, settings, expected_revision)

    def rag_candidates(self, folder, vector, settings, expected_revision, limit=12):
        """Separate image/text rankings; up to three best text chunks per candidate page."""
        q = np.asarray(vector, dtype=np.float32)
        if q.shape != (DIMENSIONS,) or not np.isfinite(q).all() or np.linalg.norm(q) == 0:
            raise ValueError(f"La pregunta necesita un embedding válido de {DIMENSIONS} dimensiones.")
        literal = vector_literal(q)
        with self.connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            self._rag_scope(conn, folder, settings, expected_revision)
            ranked = {}
            for modality in ("image", "text"):
                ranked[modality] = conn.execute("""
                    WITH scored AS (
                        SELECT e.id AS elemento_id, e.metadatos, b.contenido, b.orden,
                               1 - (b.vector <=> %s::vector) AS similitud,
                               row_number() OVER (
                                   PARTITION BY e.id ORDER BY b.vector <=> %s::vector, b.orden
                               ) AS posicion
                        FROM embeddings b JOIN elementos e ON e.id=b.elemento_id
                        WHERE e.carpeta_id=%s AND b.modalidad=%s
                    ), best AS (
                        SELECT elemento_id, similitud FROM scored WHERE posicion=1
                        ORDER BY similitud DESC, elemento_id LIMIT %s
                    )
                    SELECT s.* FROM scored s JOIN best b USING (elemento_id)
                    WHERE s.posicion <= 3
                    ORDER BY b.similitud DESC, s.elemento_id, s.posicion
                    """, (literal, literal, folder_id(folder), modality, max(1, min(limit, 24)))).fetchall()
            return ranked

    def check(self):
        with self.connect() as conn:
            return conn.execute("""
                SELECT current_database() AS base,
                       current_setting('server_version') AS postgresql,
                       (SELECT extversion FROM pg_extension WHERE extname='vector') AS pgvector,
                       (SELECT count(*) FROM carpetas) AS carpetas,
                       (SELECT count(*) FROM elementos) AS elementos,
                       (SELECT count(*) FROM embeddings) AS embeddings,
                       pg_database_size(current_database()) AS bytes
                """).fetchone()

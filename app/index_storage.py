"""Recoverable publication of the local snapshot and its PostgreSQL mirror."""
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import shutil


def atomic_json(path, data):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


class IndexStorage:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.pending = self.directory.with_name("." + self.directory.name + ".pending")
        self.backup = self.directory.with_name("." + self.directory.name + ".backup")
        self.journal = self.directory.with_name("." + self.directory.name + ".transaction.json")
        self.lockfile = self.directory.with_name("." + self.directory.name + ".lock")

    @contextmanager
    def lock(self):
        """An OS lock survives neither a crash nor a closed process; no stale PID files."""
        self.directory.parent.mkdir(parents=True, exist_ok=True)
        with self.lockfile.open("a+b") as stream:
            if not self.lockfile.stat().st_size:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise RuntimeError("Otra ejecución está actualizando esta carpeta.") from None
            try:
                yield
            finally:
                stream.seek(0)
                if os.name == "nt":
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(stream, fcntl.LOCK_UN)

    @staticmethod
    def _revision(directory):
        file = directory / "index.json"
        return json.loads(file.read_text(encoding="utf-8")).get("revision") if file.exists() else None

    def _promote(self):
        if self.directory.exists():
            self.directory.rename(self.backup)
        self.pending.rename(self.directory)

    def _restore(self, state, offline=False):
        if offline and not self.backup.exists():
            # Cleanup might already have removed the backup after a successful COMMIT.
            # Never hide the only remaining local snapshot while the DB is unavailable.
            return
        if not self.pending.exists() and self._revision(self.directory) == state["revision"]:
            # Keep the candidate until the database commit outcome is known.
            self.directory.rename(self.pending)
        if self.backup.exists():
            self.backup.rename(self.directory)

    def _clean(self):
        for directory in (self.backup, self.pending):
            if directory.exists():
                shutil.rmtree(directory)
        self.journal.unlink(missing_ok=True)

    def recover(self, database):
        if not self.journal.exists():
            return False
        state = json.loads(self.journal.read_text(encoding="utf-8"))
        try:
            if state["database"]:
                if database is None:
                    raise RuntimeError("Hay una sincronización pendiente: configura DATABASE_URL para recuperarla.")
                committed = database.current_revision(state["folder"]) == state["revision"]
            else:
                committed = state.get("committed", False)
        except Exception:
            self._restore(state, offline=True)
            raise
        if committed:
            if self._revision(self.directory) != state["revision"]:
                try:
                    self._promote()
                except OSError:
                    self._restore(state, offline=True)
                    raise
        else:
            self._restore(state)
        self._clean()
        return committed

    def prepare(self):
        if self.journal.exists():
            raise RuntimeError("Primero debe recuperarse la sincronización pendiente.")
        if self.pending.exists():
            shutil.rmtree(self.pending)
        (self.pending / "thumbs").mkdir(parents=True)
        return self.pending

    def publish(self, data, vectors, database):
        state = {"folder": data["folder"], "revision": data["revision"], "database": database is not None}
        atomic_json(self.journal, state)
        try:
            transaction = database.transaction(data, vectors, self.directory) if database else nullcontext(None)
            with transaction as result:
                self._promote()
            if database is None:
                atomic_json(self.journal, {**state, "committed": True})
        except BaseException:
            # COMMIT may have succeeded even if its reply was lost. Ask PostgreSQL.
            try:
                committed = self.recover(database)
            except Exception:
                raise RuntimeError("Sincronización pendiente de recuperación. Se conserva la copia local disponible; "
                                   "restablece PostgreSQL y vuelve a abrir la aplicación.") from None
            if not committed:
                raise
            result = {"database": "eric_busqueda_semantica", "items": len(data["items"]),
                      "vectors": len(vectors), "revision": data["revision"], "recovered": True}
        try:
            self._clean()
        except OSError:
            # The journal makes cleanup retryable on the next load.
            pass
        return result

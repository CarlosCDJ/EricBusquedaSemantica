"""Initialize/check the database, import an index, or rebuild it with the configured model."""
import argparse
import json
import sys

from search import ENV_FILE, INDEXES, Index, Model, selected_folder
from vector_database import VectorDatabase


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "check", "import", "reindex"))
    parser.add_argument("--folder", help="Absolute source folder; defaults to the last completed index")
    args = parser.parse_args()
    try:
        database = VectorDatabase.from_env(ENV_FILE)
        if database is None:
            raise RuntimeError("Configura DATABASE_URL en app/.env.")
        if args.action == "init":
            database.initialize(create=True)
        elif args.action in ("import", "reindex"):
            folder = args.folder or (INDEXES / "last.txt").read_text(encoding="utf-8").strip()
            folder = selected_folder(folder)
            index = Index(database)
            if args.action == "reindex":
                database.initialize()
                index.build(folder, Model())
                if index.progress["phase"] != "Done":
                    raise RuntimeError(index.progress.get("error") or "No se pudo reindexar la carpeta.")
            elif not index.sync_existing(folder):
                raise RuntimeError("Esta carpeta no tiene un índice local completo y compatible.")
            print(json.dumps(index.database_status, ensure_ascii=False, indent=2))
        print(json.dumps(database.check(), ensure_ascii=False, indent=2))
        return 0
    except (RuntimeError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

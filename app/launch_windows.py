"""Windows launcher: prepare the external environment, run, and clean it up."""
import os
from pathlib import Path
import shutil
import subprocess
import sys


APP = Path(__file__).resolve().parent


def main() -> int:
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        print("No se encuentra LOCALAPPDATA; no se ha creado ni borrado ningun entorno.")
        return 1

    # Only this explicitly designated disposable environment is ever removed.
    environment = Path(local_appdata) / "EricBusquedaSemantica" / "venv"
    python = environment / "Scripts" / "python.exe"
    if environment.exists():
        print("Eliminando el entorno de una ejecucion anterior...", flush=True)
        try:
            shutil.rmtree(environment)
        except OSError as exc:
            print(f"No se pudo eliminar el entorno anterior: {exc}", file=sys.stderr, flush=True)
            print("Cierra cualquier otra ejecucion de la aplicacion y vuelve a intentarlo.",
                  file=sys.stderr, flush=True)
            return 1
    result = 0
    try:
        print(f"Preparando entorno temporal: {environment}", flush=True)
        subprocess.run([sys.executable, "-m", "venv", str(environment)], check=True)
        print("Instalando dependencias; esto puede tardar unos minutos...", flush=True)
        subprocess.run([str(python), "-m", "pip", "install", "--no-cache-dir",
                        "-r", str(APP / "requirements.txt")], check=True)
        print("Arrancando. Para terminar y borrar el entorno, pulsa Ctrl+C aqui.", flush=True)
        env = os.environ.copy()
        env["ERIC_SEARCH_DEFAULT_BROWSER"] = "1"
        result = subprocess.run([str(python), str(APP / "search.py")], cwd=APP, env=env).returncode
    except KeyboardInterrupt:
        print("\nCerrando la aplicacion...", flush=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"No se pudo iniciar la aplicacion: {exc}", file=sys.stderr, flush=True)
        result = 1
    finally:
        if environment.exists():
            print("Eliminando el entorno temporal...", flush=True)
            try:
                shutil.rmtree(environment)
                print("Entorno eliminado. La clave y los indices se conservan.", flush=True)
            except OSError as exc:
                print(f"No se pudo eliminar el entorno: {exc}", file=sys.stderr, flush=True)
                print(f"Puedes borrarlo despues: {environment}", file=sys.stderr, flush=True)
                result = 1
    return result


if __name__ == "__main__":
    sys.exit(main())

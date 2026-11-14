"""Run the native folder dialog on its own main thread, outside HTTP workers."""
import json
import sys


def choose_folder():
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        return filedialog.askdirectory(
            parent=root, title="Selecciona la carpeta que quieres indexar", mustexist=True
        ) or None
    finally:
        root.destroy()


if __name__ == "__main__":
    try:
        folder = choose_folder()
    except Exception as exc:
        print(f"No se pudo abrir el selector: {exc}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(folder, ensure_ascii=True))

"""Run a native Windows folder dialog in a separate process."""
import subprocess
import sys
from pathlib import Path


def choose(initial="", mode="folder"):
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), initial, mode],
                            capture_output=True, check=True, encoding="utf-8",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return result.stdout.strip()


def choose_word():
    return choose(mode='word')


if __name__ == "__main__":
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    if sys.argv[2] == 'exe':
        path = filedialog.askopenfilename(parent=root, title='选择 SumatraPDF.exe', filetypes=[('SumatraPDF', 'SumatraPDF.exe')])
    elif sys.argv[2] == 'word':
        path = filedialog.askopenfilename(parent=root, title='选择 Word 文件',
                                          filetypes=[('Word', '*.docx *.doc')])
    else:
        path = filedialog.askdirectory(parent=root, initialdir=sys.argv[1] or None,
                                   title="选择共享文件夹", mustexist=True)
    root.destroy()
    sys.stdout.reconfigure(encoding="utf-8")
    print(path, end="")

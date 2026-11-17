"""Open the local sample workbench in a standalone Edge app window."""
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from stability96_web import make_server


def find_edge():
    on_path = shutil.which("msedge")
    if on_path:
        return Path(on_path)
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        directory = os.environ.get(key)
        if directory:
            executable = Path(directory) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if executable.is_file():
                return executable
    return None


def main():
    edge = find_edge()
    if edge is None:
        print("Microsoft Edge was not found. Run Start-Web.bat to open the browser version.")
        return 1
    with make_server() as server, tempfile.TemporaryDirectory(
            prefix="sample-stability96-window-", ignore_cleanup_errors=True) as profile:
        url = f"http://127.0.0.1:{server.server_port}/"
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            result = subprocess.run([
                str(edge), f"--app={url}", f"--user-data-dir={profile}",
                "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
            ], check=False)
            return result.returncode
        except OSError as error:
            print(f"Could not open the desktop window: {error}")
            return 1
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    raise SystemExit(main())

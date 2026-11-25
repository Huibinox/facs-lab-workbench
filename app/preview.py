"""Launch the preview with its bundled data copies and separate local settings."""
import json
import os
import shutil
from pathlib import Path

root = Path(__file__).resolve().parent.parent
original_local = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
local = original_local / "FACS-Workbench-V4"
os.environ["LOCALAPPDATA"] = str(local)
# Bring forward existing connections only when the preview has no saved setting.
for relative in ["FACS Lab Workbench/settings.json", "FACS Lab Workbench/tasks.json",
                 "FACS Lab Workbench/pdf.json", "SampleStability96/config.json",
                 "AssayFileLibrary/settings.json"]:
    destination = local / relative
    source = original_local / relative
    if not destination.exists() and source.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
settings = local / "FACS Lab Workbench"
settings.mkdir(parents=True, exist_ok=True)
for name, data in {
    "settings.json": {"schedule": str(root / "migrated-data" / "Schedule")},
    "tasks.json": {"folder": str(root / "migrated-data" / "TeamTasks"), "actor": "Guibin Huang"},
}.items():
    path = settings / name
    if not path.exists():
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

from workbench import main
raise SystemExit(main())

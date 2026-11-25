"""One-time migration of existing Workbench JSON names to the People roster.

Usage: py -3 migrate_people_data.py SOURCE_FOLDER OUTPUT_FOLDER
"""
import copy
import json
import sys
from pathlib import Path

from people import seed
from shared_storage import atomic_json


def map_names():
    people = seed()["people"]
    return {value.casefold(): person["name"] for person in people for value in [person["name"], *person["aliases"]]}


def canonical(value, aliases):
    text = str(value or "").strip()
    return aliases.get(text.casefold(), text)


def pi_names(value, aliases):
    text = str(value or "").strip()
    if not text:
        return ""
    import re
    values = re.split(r"\s*(?:/|,|，|、|;|；|&|和)\s*", text)
    result = []
    for value in values:
        name = canonical(value, aliases)
        if name and name not in result:
            result.append(name)
    return " / ".join(result)


def migrate(source, output):
    source, output = Path(source), Path(output)
    aliases = map_names()
    report = {"source": str(source), "files": {}}

    schedule = json.loads((source / "schedule.json").read_text(encoding="utf-8-sig"))
    for row in schedule["shifts"]:
        row["staff"] = canonical(row.get("staff"), aliases)
        row["pi"] = canonical(row.get("pi"), aliases)
    atomic_json(output / "Schedule" / "data" / "schedule.json", schedule)
    report["files"]["schedule.json"] = {"shifts": len(schedule["shifts"])}

    people = seed()
    atomic_json(output / "Schedule" / "admin" / "people.json", people)
    # Keep the legacy view for rollback/older Schedule copies; People is authoritative.
    legacy = {
        "staff": [{"name": p["name"], "active": p["active"]} for p in people["people"] if "Analyst" in p["roles"]],
        "pi": [{"name": p["name"], "active": p["active"]} for p in people["people"] if "PI" in p["roles"]],
    }
    atomic_json(output / "Schedule" / "admin" / "personnel.json", legacy)
    report["files"]["people.json"] = {"people": len(people["people"]), "active": sum(p["active"] for p in people["people"])}

    tasks = json.loads((source / "team-tasks.json").read_text(encoding="utf-8-sig"))
    for task in tasks["tasks"]:
        for key in ("creator", "assignee", "completed_by"):
            if task.get(key) and task[key] != "General":
                task[key] = canonical(task[key], aliases)
        for event in task.get("history", []):
            if event.get("actor"):
                event["actor"] = canonical(event["actor"], aliases)
    atomic_json(output / "TeamTasks" / "team-tasks.json", tasks)
    report["files"]["team-tasks.json"] = {"tasks": len(tasks["tasks"])}

    inventory = json.loads((source / "inventory.json").read_text(encoding="utf-8-sig"))
    for box in inventory["boxes"]:
        if box.get("owner"):
            box["owner"] = canonical(box["owner"], aliases)
        if box.get("updated_by"):
            box["updated_by"] = canonical(box["updated_by"], aliases)
    for item in inventory["items"]:
        if item.get("auditor"):
            item["auditor"] = canonical(item["auditor"], aliases)
        for event in item.get("history", []):
            if event.get("actor") and event["actor"] != "migration":
                event["actor"] = canonical(event["actor"], aliases)
    atomic_json(output / "TeamTasks" / "inventory.json", inventory)
    report["files"]["inventory.json"] = {"boxes": len(inventory["boxes"]), "items": len(inventory["items"])}

    workload = json.loads((source / "workload.json").read_text(encoding="utf-8-sig"))
    workload["admins"] = ["Guibin Huang"]
    for project in workload["projects"]:
        project["pi"] = pi_names(project.get("pi"), aliases)
        for key in ("created_by", "updated_by"):
            if project.get(key) and project[key] != "migration":
                project[key] = canonical(project[key], aliases)
        for event in project.get("history", []):
            if event.get("actor") and event["actor"] != "migration":
                event["actor"] = canonical(event["actor"], aliases)
            if "pi" in event.get("changes", {}):
                values = event["changes"]["pi"]
                event["changes"]["pi"] = [pi_names(v, aliases) for v in values] if isinstance(values, list) else pi_names(values, aliases)
    for entry in workload["entries"]:
        entry["operator"] = canonical(entry.get("operator"), aliases)
        for key in ("created_by", "updated_by"):
            if entry.get(key) and entry[key] != "migration":
                entry[key] = canonical(entry[key], aliases)
        for event in entry.get("history", []):
            if event.get("actor") and event["actor"] != "migration":
                event["actor"] = canonical(event["actor"], aliases)
            if "operator" in event.get("changes", {}):
                values = event["changes"]["operator"]
                event["changes"]["operator"] = [canonical(v, aliases) for v in values] if isinstance(values, list) else canonical(values, aliases)
    atomic_json(output / "TeamTasks" / "workload.json", workload)
    report["files"]["workload.json"] = {"projects": len(workload["projects"]), "entries": len(workload["entries"]), "admins": workload["admins"]}
    atomic_json(output / "migration-report.json", report)
    return report


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: py -3 migrate_people_data.py SOURCE_FOLDER OUTPUT_FOLDER")
    result = migrate(sys.argv[1], sys.argv[2])
    print(json.dumps(result, ensure_ascii=False, indent=2))

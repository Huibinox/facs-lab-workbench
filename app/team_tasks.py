"""Shared-folder tasks using the common persistence helper and People roster."""
import hashlib
import hmac
import json
import os
import uuid
from datetime import date, datetime
from pathlib import Path

from people import ADMIN, is_supervisor
from shared_storage import atomic_json, cached_json

# Local first-use verification. Only the hash of the derived token ships with the app.
_ADMIN_SALT = bytes.fromhex("c14a895384a50f903b19d2b3e1c20e55")
_ADMIN_DIGEST = "b6db8af971b6fe4e2835ea99ec8daec5b5ac05cc72a92158ef906d798aae3089"

EMPTY = {"schema": 1, "tasks": []}


class TeamTasks:
    def __init__(self, schedule):
        self.schedule = schedule
        self.config = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "FACS Lab Workbench" / "tasks.json"

    @property
    def people(self):
        return self.schedule.store.people

    @property
    def admin_token(self):
        return self.config.with_name("admin-local.json")

    def admin_verified(self):
        try:
            token = bytes.fromhex(json.loads(self.admin_token.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return False
        return hmac.compare_digest(hashlib.sha256(token).hexdigest(), _ADMIN_DIGEST)

    def verify_actor(self, actor, password):
        if actor != ADMIN or self.admin_verified():
            return
        if not isinstance(password, str) or not password:
            raise ValueError("请在共享设置中输入管理员密码。")
        token = hashlib.pbkdf2_hmac("sha256", password.encode(), _ADMIN_SALT, 600000)
        if not hmac.compare_digest(hashlib.sha256(token).hexdigest(), _ADMIN_DIGEST):
            raise ValueError("管理员密码错误，请重新输入。")
        atomic_json(self.admin_token, token.hex())

    def settings(self):
        try:
            settings = json.loads(self.config.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"folder": "", "actor": ""}

        # Existing installations may have an administrator selected before upgrading.
        actor = settings.get("actor")
        if actor and not self.admin_verified() and self.people.canonical(actor) == ADMIN:
            settings["actor"] = ""
        return settings

    def configure(self, data):
        folder = Path(str(data.get("folder", "")).strip())
        actor = self.people.canonical(data.get("actor"), required=True)
        active = {p["name"] for p in self.people.active()}
        if not folder.is_absolute() or not folder.is_dir() or actor not in active:
            raise ValueError("请选择可访问的共享文件夹，并从 People 中选择姓名。")
        self.verify_actor(actor, data.get("password"))
        self.config.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(self.config, {"folder": str(folder), "actor": actor})
        return self.listing()

    def store(self):
        settings = self.settings()
        folder = settings.get("folder", "")
        if not folder or not settings.get("actor") or not Path(folder).is_dir():
            raise ValueError("请先设置姓名和共享文件夹。")
        return type(self.schedule.store)(Path(folder))

    @staticmethod
    def read(store):
        try:
            return json.loads((store.directory / "team-tasks.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return json.loads(json.dumps(EMPTY))

    @staticmethod
    def read_notices(path):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"revision": "", "items": []}
        if (not isinstance(state, dict) or not isinstance(state.get("revision"), str)
                or not isinstance(state.get("items"), list)
                or not all(isinstance(item, str) for item in state["items"])):
            raise ValueError("公告文件格式异常。")
        return state

    def notices(self, data=None):
        settings = self.settings()
        roster = self.people.snapshot()
        actor = roster.canonical(settings.get("actor"))
        person = next((p for p in roster.active() if p["name"] == actor), None)
        editable = (actor == ADMIN and self.admin_verified()) or is_supervisor(person)
        if data is not None and not editable:
            raise ValueError("只有已验证的管理员或在职主管可以发布公告。")
        folder = settings.get("folder")
        if not folder or not Path(folder).is_dir():
            raise ValueError("请先连接团队共享文件夹。")
        path = Path(folder) / "notices.json"
        if data is None:
            return dict(self.read_notices(path), editable=editable)
        items = data.get("items")
        if (not isinstance(items, list) or len(items) > 12
                or any(not isinstance(item, str) or not item.strip() or len(item) > 160
                       or len(item.splitlines()) != 1 for item in items)):
            raise ValueError("最多 12 条公告，每条 1 至 160 字。")
        store = type(self.schedule.store)(path.parent)
        with store.locked():
            if self.read_notices(path)["revision"] != data.get("revision"):
                raise ValueError("公告已更新，请复制草稿后关闭编辑框，刷新再编辑。")
            state = dict(revision=uuid.uuid4().hex, items=[item.strip() for item in items])
            atomic_json(path, state)
        return dict(state, editable=True)

    def listing(self):
        roster = self.people.snapshot()
        settings = self.settings()
        names = [p["name"] for p in roster.active()]
        actor = roster.canonical(settings.get("actor"))
        if actor:
            settings["actor"] = actor
        tasks = []
        if settings.get("folder"):
            store = self.store()
            def locked_read():
                with store.locked():
                    return self.read(store)
            tasks = cached_json(store.directory / "team-tasks.json", EMPTY, locked_read)["tasks"]
            for task in tasks:
                for key in ("creator", "assignee", "completed_by"):
                    if task.get(key) and task[key] != "General":
                        task[key] = roster.canonical(task[key])
        return {"settings": settings, "people": names, "assignees": names + ["General"], "tasks": tasks}

    def action(self, data):
        store = self.store()
        actor = self.people.canonical(self.settings()["actor"], required=True)
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        with store.locked():
            state = self.read(store)
            if data.get("kind") == "create":
                title, note = str(data.get("title", "")).strip(), str(data.get("note", "")).strip()
                assignee = data.get("assignee")
                if assignee != "General":
                    assignee = self.people.canonical(assignee, required=True)
                allowed = {p["name"] for p in self.people.active()} | {"General"}
                if not title or len(title) > 200 or len(note) > 2000 or assignee not in allowed:
                    raise ValueError("请填写事项，并选择 People 中的人员或 General。")
                due = data.get("due", "")
                if due:
                    due = date.fromisoformat(due).isoformat()
                state["tasks"].append({"id": uuid.uuid4().hex, "title": title, "note": note,
                    "creator": actor, "assignee": assignee, "due": due, "created": now,
                    "completed": False, "completed_by": "", "completed_at": "", "revision": 1, "history": []})
            elif data.get("kind") == "complete":
                task = next((t for t in state["tasks"] if t["id"] == data.get("id")), None)
                if not task or task["revision"] != data.get("revision"):
                    raise ValueError("事项已被其他人更新，请刷新后再操作。")
                completed = data.get("completed")
                if not isinstance(completed, bool):
                    raise ValueError("状态无效。")
                task.update(completed=completed, completed_by=actor if completed else "",
                            completed_at=now if completed else "", revision=task["revision"] + 1)
                task.setdefault("history", []).append({"actor": actor, "at": now, "completed": completed})
            else:
                raise ValueError("操作无效。")
            atomic_json(store.directory / "team-tasks.json", state)
        return self.listing()

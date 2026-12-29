"""Canonical People roster shared by Schedule, Tasks, Inventory and Workload."""
from __future__ import annotations

import copy
import re
import uuid
from pathlib import Path

from shared_storage import atomic_json, cached_json, file_lock

ADMIN = "Guibin Huang"
ROLES = ("Analyst", "PI")
NAME = re.compile(r"^[A-Za-z]+(?:[ '-][A-Za-z]+)+$")
DEFAULTS = [
    ("Guibin Huang", ["Analyst"], ["GBH"], True),
    ("Chenyu Wei", ["Analyst"], ["CYW"], True),
    ("Dan Wang", ["Analyst"], ["Dan Wang0120", "DAW"], True),
    ("Jing Yu", ["Analyst"], ["JIYU"], True),
    ("Bailu Li", ["Analyst"], ["BLLI"], True),
    ("Guofu Lu", ["Analyst"], [], False),
    ("Yaru Xu", ["PI"], ["许亚茹"], True),
    ("Shenglei Yuan", ["PI"], ["苑胜垒"], True),
    ("Xiaohui Wang", ["PI"], ["王小辉"], True),
    ("Zhimei Gao", ["PI"], ["高志梅"], True),
    ("Nannan Kong", ["PI"], ["孔楠楠"], True),
    ("Xiaofeng Li", ["PI"], [], False),
]


def is_supervisor(person):
    return bool(person and person.get("active") and not person.get("removed")
                and person["name"] != ADMIN and person.get("supervisor") is True)


def seed():
    return {"schema": 1, "people": [
        {"id": uuid.uuid5(uuid.NAMESPACE_URL, "facs-people:" + name).hex,
         "name": name, "aliases": aliases, "roles": roles, "active": active,
         "admin": name == ADMIN}
        for name, roles, aliases, active in DEFAULTS
    ]}


def _legacy_seed(roster):
    state = seed()
    by_name = {p["name"].casefold(): p for p in state["people"]}
    for legacy_role, role in (("staff", "Analyst"), ("pi", "PI")):
        for old in roster.get(legacy_role, []):
            name = str(old.get("name", "")).strip()
            if not name:
                continue
            person = by_name.get(name.casefold())
            if person:
                person["active"] = bool(old.get("active", True))
                if role not in person["roles"]:
                    person["roles"].append(role)
            elif NAME.fullmatch(name):
                state["people"].append({"id": uuid.uuid4().hex, "name": name,
                    "aliases": [], "roles": [role], "active": bool(old.get("active", True)), "admin": False})
    return state


class PeopleStore:
    def __init__(self, schedule_store):
        self.store = schedule_store
        self.directory = schedule_store.directory.parent / "admin"
        self.path = self.directory / "people.json"
        self.legacy_path = self.directory / "personnel.json"

    def _fresh(self):
        try:
            return self._validate(__import__("json").loads(self.path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            pass
        # Home and notices can request the first roster simultaneously.
        with file_lock(self.directory / "people-init.lock"):
            if self.path.exists():
                return self._validate(__import__("json").loads(self.path.read_text(encoding="utf-8")))
            try:
                roster = __import__("json").loads(self.legacy_path.read_text(encoding="utf-8"))
                state = _legacy_seed(roster)
            except FileNotFoundError:
                state = seed()
            self.directory.mkdir(parents=True, exist_ok=True)
            atomic_json(self.path, state)
            return state

    def read(self):
        if not self.path.exists():
            return self._fresh()
        def locked_read():
            with self.store.locked():
                return self._fresh()
        return self._validate(cached_json(self.path, seed(), locked_read))

    @staticmethod
    def _validate(state):
        if not isinstance(state, dict) or state.get("schema") != 1 or not isinstance(state.get("people"), list):
            raise ValueError("People 名单格式无效。")
        seen = set()
        for person in state["people"]:
            if not isinstance(person, dict) or not NAME.fullmatch(str(person.get("name", ""))):
                raise ValueError("People 姓名格式无效。")
            roles = person.get("roles", [])
            if "Supervisor" in roles or "主管" in roles:
                person["roles"] = [r for r in roles if r not in ("Supervisor", "主管")]
                person["supervisor"] = True
            person.setdefault("supervisor", person.get("is_supervisor") is True)
            if person["name"] == ADMIN:
                person["supervisor"] = False
            if not set(person.get("roles", [])).issubset(ROLES) or not person.get("roles"):
                raise ValueError("People 角色无效。")
            if not isinstance(person.get("aliases", []), list) or not isinstance(person.get("active"), bool):
                raise ValueError("People 记录格式无效。")
            for value in [person["name"], *person["aliases"]]:
                key = str(value).strip().casefold()
                if not key or key in seen:
                    raise ValueError("People 姓名或别名重复。")
                seen.add(key)
            person["admin"] = person["name"] == ADMIN
        return state

    def snapshot(self):
        return PeopleSnapshot(self.read())

    def alias_map(self, role=None, include_removed=True):
        result = {}
        for person in self.read()["people"]:
            if role and role not in person["roles"]:
                continue
            if person.get("removed") and not include_removed:
                continue
            for value in [person["name"], *person.get("aliases", [])]:
                result[value.strip().casefold()] = person["name"]
        return result

    def canonical(self, value, role=None, required=False):
        text = str(value or "").strip()
        found = self.alias_map(role).get(text.casefold())
        if required and not found:
            raise ValueError("请选择 People 名单中的人员。")
        return found or text

    def active(self, role=None):
        return sorted((p for p in self.read()["people"] if p.get("active") and not p.get("removed")
                       and (not role or role in p["roles"])), key=lambda p: p["name"].casefold())

    def personnel(self):
        state = self.read()
        return {
            "staff": [{"name": p["name"], "active": bool(p.get("active") and not p.get("removed"))}
                      for p in state["people"] if "Analyst" in p["roles"]],
            "pi": [{"name": p["name"], "active": bool(p.get("active") and not p.get("removed"))}
                   for p in state["people"] if "PI" in p["roles"]],
        }

    def listing(self, actor=""):
        roster = self.snapshot()
        actor = roster.canonical(actor)
        people = [copy.deepcopy(p) for p in roster.read()["people"] if not p.get("removed")]
        people.sort(key=lambda p: (not p["active"], p["name"].casefold()))
        return {"schema": 1, "actor": actor, "is_admin": actor == ADMIN,
                "roles": list(ROLES), "people": people,
                "analysts": [p["name"] for p in roster.active("Analyst")],
                "pis": [p["name"] for p in roster.active("PI")]}

    def action(self, data, actor):
        actor = self.canonical(actor)
        if actor != ADMIN:
            raise PermissionError("只有 Guibin Huang 可以修改 People 名单。")
        kind = str(data.get("kind", ""))
        with self.store.locked():
            state = self._fresh()
            people = state["people"]
            person = next((p for p in people if p.get("id") == data.get("id")), None)
            if kind == "save":
                name = str(data.get("name", "")).strip()
                if not NAME.fullmatch(name) or any(ch.isdigit() for ch in name):
                    raise ValueError("英文名请使用 Given Family 顺序，只能包含英文字母、空格、连字符或撇号。")
                roles = [r for r in data.get("roles", []) if r in ROLES]
                if not roles:
                    raise ValueError("请至少选择 Analyst 或 PI。")
                aliases = []
                for raw in data.get("aliases", []):
                    value = str(raw).strip()
                    if value and value.casefold() != name.casefold() and value.casefold() not in {a.casefold() for a in aliases}:
                        aliases.append(value)
                if person is None:
                    person = {"id": uuid.uuid4().hex, "name": name, "aliases": aliases,
                              "roles": roles, "active": True, "admin": name == ADMIN}
                    people.append(person)
                else:
                    old = person["name"]
                    if old == ADMIN and name != ADMIN:
                        raise ValueError("Guibin Huang 是固定管理员，不能重命名。")
                    if old.casefold() != name.casefold() and old.casefold() not in {a.casefold() for a in aliases}:
                        aliases.insert(0, old)
                    person.update(name=name, aliases=aliases, roles=roles,
                                  active=bool(data.get("active", True)), admin=name == ADMIN)
                if "supervisor" in data:
                    if not isinstance(data["supervisor"], bool) or (name == ADMIN and data["supervisor"]):
                        raise ValueError("管理员不能兼任主管。")
                    person["supervisor"] = data["supervisor"]
                    person.pop("is_supervisor", None)
            elif kind in ("disable", "enable", "remove"):
                if not person:
                    raise ValueError("找不到该人员。")
                if person["name"] == ADMIN and kind != "enable":
                    raise ValueError("Guibin Huang 是固定管理员，不能停用或移除。")
                if kind == "remove":
                    person.update(active=False, removed=True, admin=False)
                else:
                    person["active"] = kind == "enable"
            else:
                raise ValueError("操作无效。")
            self._validate(state)
            atomic_json(self.path, state)
        return self.listing(actor)


class PeopleSnapshot:
    """Read-only roster for one response, with name maps built once per role."""

    def __init__(self, state):
        self.state = state
        self.maps = {}

    def read(self):
        return self.state

    def alias_map(self, role=None, include_removed=True):
        key = (role, include_removed)
        if key not in self.maps:
            self.maps[key] = PeopleStore.alias_map(self, role, include_removed)
        return self.maps[key]

    canonical = PeopleStore.canonical
    active = PeopleStore.active

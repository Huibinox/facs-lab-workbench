"""Personal time off, saved separately from the experiment draft."""
import json
import re
import uuid
from datetime import date, timedelta

from people import is_supervisor
from shared_storage import atomic_json

PRESETS = {"day": ("08:30", "17:30"), "am": ("08:30", "12:00"), "pm": ("13:00", "17:30")}
CLOCK = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d", re.ASCII)


class Overlap(ValueError):
    def __init__(self, message, version):
        super().__init__(message)
        self.version = version


def interval(data):
    kind = data.get("period")
    if kind not in ("day", "am", "pm", "custom"):
        raise ValueError("请选择休息时段。")
    first, last = data.get("first"), data.get("last")
    try:
        if any(date.fromisoformat(d).isoformat() != d for d in (first, last)) or first > last:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("请选择有效的起止日期。") from None
    start, end = PRESETS.get(kind, (data.get("start"), data.get("end")))
    if not all(isinstance(t, str) and CLOCK.fullmatch(t) for t in (start, end)):
        raise ValueError("请填写起止时间。")
    if (first, start) >= (last, end):
        raise ValueError("结束时间必须晚于开始时间。")
    return dict(first=first, last=last, start=start, end=end, period=kind)


def day_span(row, day):
    """Presets repeat each day. Custom intervals run continuously across midnight."""
    if row["period"] != "custom":
        return row["start"], row["end"]
    return (row["start"] if day == row["first"] else "00:00",
            row["end"] if day == row["last"] else "24:00")


def overlaps(left, right):
    first, last = max(left["first"], right["first"]), min(left["last"], right["last"])
    if first > last:
        return False
    # Interior days share the same time bounds; no need to expand long ranges.
    days = {first, last}
    if first != last:
        days.add((date.fromisoformat(first) + timedelta(days=1)).isoformat())
    for day in days:
        start, end = day_span(left, day)
        other_start, other_end = day_span(right, day)
        if max(start, other_start) < min(end, other_end):
            return True
    return False


def conflicts(leave, shift):
    return (leave["state"] != "rejected" and leave["name"] in (shift["staff"], shift["pi"])
            and overlaps(leave, dict(first=shift["date"], last=shift["date"],
                                    start=shift["start"], end=shift["end"], period="custom")))


class LeaveBook:
    def __init__(self, store):
        self.store = store
        self.path = store.directory / "time-off.json"

    def read(self):
        roster = self.store.people.snapshot()
        name = roster.canonical(self.store.current_actor())
        person = next((p for p in roster.active() if p["name"] == name), None)
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            state = {"version": "initial", "items": []}
        for row in state["items"]:
            row["name"] = roster.canonical(row["name"])
        return dict(state, actor=name if person else "", supervisor=is_supervisor(person))

    @staticmethod
    def visible(state):
        return dict(state, items=[r for r in state["items"]
                                 if r["state"] != "rejected" or r["name"] == state["actor"]])

    def change(self, data):
        with self.store.locked():
            state = self.read()
            actor, supervisor = state["actor"], state["supervisor"]
            if not actor or data.get("actor") != actor:
                raise ValueError("当前人员已变化，请确认姓名后重新打开。")
            rows = state["items"]
            action = data.get("action")
            row = next((r for r in rows if r["id"] == data.get("id")), None)
            if action == "create":
                row = dict(id=uuid.uuid4().hex, name=actor)
                rows.append(row)
            elif not row or row["revision"] != data.get("revision"):
                raise ValueError("申请已变化或已撤销，请关闭后重新打开。")
            if action in ("approve", "reject"):
                if not supervisor or actor == row["name"] or row["state"] != "pending":
                    raise ValueError("仅主管可审批他人待处理的休息。")
                row.update(state="approved" if action == "approve" else "rejected", reviewer=actor)
            elif actor != row["name"]:
                raise ValueError("只能修改或撤销自己的休息。")
            elif action == "cancel":
                rows.remove(row)
            elif action in ("create", "edit"):
                row.update(interval(data), state="approved" if supervisor else "pending")
                row.pop("reviewer", None)
                for other in rows:
                    if other is row or other["name"] != actor or other["state"] == "rejected":
                        continue
                    if overlaps(row, other):
                        raise ValueError("与本人已有休息重叠，请修改原申请。")
            else:
                raise ValueError("未知操作。")
            if action in ("create", "edit", "approve"):
                schedule = self.store.read()
                for shift in schedule["shifts"]:
                    if conflicts(row, shift) and data.get("confirmed") != schedule["version"]:
                        raise Overlap(f'{shift["date"]} {shift["start"]}–{shift["end"]} 的「{shift["task"]}」与休息重叠。', schedule["version"])
            row["revision"] = state["version"] = uuid.uuid4().hex
            atomic_json(self.path, dict(version=state["version"], items=rows))
            return self.visible(state)

from dataclasses import dataclass, field
from datetime import date, datetime, time
from enum import Enum
from typing import Any, Dict, List, Optional


class TypeofTime(Enum):
    BEFORE = 0
    AT = 1
    AFTER = 2


class WeekDay(Enum):
    Monday = 1
    Tuesday = 2
    Wednesday = 3
    Thursday = 4
    Friday = 5
    Saturday = 6
    Sunday = 7


class TimeOfTrigger:
    def __init__(
        self,
        minutes: int,
        typeOfTrigger: TypeofTime,
        buttonURL: str = "",
        *,
        name: str = "",
        uid: str | None = None,
        actionType: str = "companion",
        api: Optional[Dict[str, Any]] = None,
        timer: Optional[Dict[str, Any]] = None,
        preset_action: Optional[Dict[str, Any]] = None,
        atem_audio: Optional[Dict[str, Any]] = None,
        enabled: bool = True,
    ) -> None:
        self.minutes = minutes
        self.typeOfTrigger = typeOfTrigger
        self.buttonURL = buttonURL
        self.name = str(name or "").strip()
        self.uid = str(uid).strip() if uid is not None else None
        self.actionType = (actionType or "companion").lower()
        self.api: Optional[Dict[str, Any]] = api if isinstance(api, dict) else None
        self.timer: Optional[Dict[str, Any]] = timer if isinstance(timer, dict) else None
        self.preset_action = preset_action if isinstance(preset_action, dict) else None
        self.atem_audio = atem_audio if isinstance(atem_audio, dict) else None
        self.enabled = bool(enabled)

        if typeOfTrigger == TypeofTime.BEFORE:
            self.offset_minutes = -minutes
        elif typeOfTrigger == TypeofTime.AT:
            self.offset_minutes = 0
        elif typeOfTrigger == TypeofTime.AFTER:
            self.offset_minutes = minutes
        else:
            raise ValueError("Impossible Selection")

    def to_dict(self) -> dict:
        out: dict[str, Any] = {
            "minutes": int(self.minutes),
            "typeOfTrigger": self.typeOfTrigger.name,
            "enabled": bool(getattr(self, "enabled", True)),
        }

        if self.uid:
            out["uid"] = self.uid
        if self.name:
            out["name"] = self.name

        if self.actionType in ("videohub_preset", "routing_preset"):
            out["actionType"] = self.actionType
            out["preset_action"] = self.preset_action or {}
        elif self.actionType == "api":
            out["actionType"] = "api"
            out["api"] = self.api or {}
        elif self.actionType == "timer":
            out["actionType"] = "timer"
            out["timer"] = self.timer or {}
        elif self.actionType == "atem_audio":
            out["actionType"] = "atem_audio"
            out["atem_audio"] = self.atem_audio or {}
        else:
            # Backward compatible default
            out["actionType"] = "companion"
            out["buttonURL"] = self.buttonURL

        return out

    def __lt__(self, other: "TimeOfTrigger") -> bool:
        return self.offset_minutes < other.offset_minutes

    def __str__(self) -> str:
        return str(self.offset_minutes)


class Event:
    def __init__(
        self,
        name: str,
        id: int | None,
        day: WeekDay,
        event_date: date,
        event_time: time,
        repeating: bool,
        times: List["TimeOfTrigger"],
        active: bool = True,
        end_date: date | None = None,
        skipped_dates: List[date] | None = None,
    ) -> None:
        self.name = name
        # primary key id (may be None for older records until storage assigns one)
        self.id = id
        self.day = day
        self.date = event_date
        self.time = event_time
        self.repeating = repeating
        self.active = active
        self.times = times
        self.end_date = end_date
        self.skipped_dates = list(skipped_dates or [])

    def occurs_on(self, value: date, *, include_skipped: bool = False) -> bool:
        """Installation-local event dates; exceptions belong to the start date, not cue due dates."""
        if value < self.date or (self.end_date is not None and value > self.end_date):
            return False
        matches = value.isoweekday() == self.day.value if self.repeating else value == self.date
        return matches and (include_skipped or value not in self.skipped_dates)

    def __str__(self) -> str:
        idpart = f"#{self.id} " if getattr(self, "id", None) is not None else ""
        return f"   {idpart}{self.name}   \n" + (len(self.name) + 6) * "-" + "\n"


@dataclass(order=True)
class TriggerJob:
    due: datetime
    event: Event = field(compare=False)
    occurrence: datetime = field(compare=False)
    trigger_index: int = field(compare=True)
    trigger: TimeOfTrigger = field(compare=False)

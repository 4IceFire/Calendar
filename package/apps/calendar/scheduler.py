import heapq
import os
import threading
import time as t
from datetime import datetime, timedelta
from typing import Callable, List, Optional
import json
import sqlite3
import requests

from package.apps.calendar.models import Event, TriggerJob
from package.apps.calendar import storage, utils
logger = utils.get_logger()

_button_templates_cache: dict = {"mtime": None, "labels_by_url": {}}


def _activity_log_scheduler_event(
    *,
    action: str,
    summary: str,
    status: str,
    job: TriggerJob,
    details: dict | None = None,
) -> None:
    """Best-effort Activity Log writer for the standalone scheduler process."""

    try:
        db_path = utils.get_project_path("auth.db")
        # Activity logging is diagnostic and must never hold up later cues for
        # SQLite's default five-second busy timeout.
        conn = sqlite3.connect(str(db_path), timeout=0.5)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS activity_log (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  ts TEXT NOT NULL,
                  actor_user_id INTEGER,
                  actor_username TEXT,
                  actor_display TEXT,
                  source TEXT NOT NULL DEFAULT 'system',
                  action TEXT NOT NULL,
                  target_type TEXT,
                  target_id TEXT,
                  status TEXT NOT NULL DEFAULT 'info',
                  summary TEXT,
                  details_json TEXT,
                  ip TEXT,
                  request_path TEXT
                )
                """
            )
            payload = {
                "event_id": getattr(job.event, "id", None),
                "event_name": getattr(job.event, "name", ""),
                "trigger_index": getattr(job, "trigger_index", None),
                "trigger_name": _resolve_trigger_display_name(job.trigger),
                "due": job.due.strftime("%Y-%m-%d %H:%M:%S") if getattr(job, "due", None) else None,
                "offset_minutes": getattr(job.trigger, "offset_minutes", 0),
            }
            if details:
                payload.update(details)
            conn.execute(
                """
                INSERT INTO activity_log(
                  ts,actor_display,source,action,target_type,target_id,status,summary,details_json
                )
                VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "Scheduler",
                    "scheduler",
                    str(action or "scheduler.trigger"),
                    "calendar_event",
                    str(getattr(job.event, "id", "") or ""),
                    str(status or "info"),
                    str(summary or ""),
                    json.dumps(payload, ensure_ascii=False),
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def _read_button_templates_any() -> list[dict]:
    """Read button_templates.json in either legacy list or tree format."""
    path = utils.get_project_path("button_templates.json")
    try:
        raw = json.loads(path.read_text(encoding="utf-8") or "[]")
    except Exception:
        return []

    if isinstance(raw, dict):
        templates = raw.get("templates")
        return templates if isinstance(templates, list) else []
    if isinstance(raw, list):
        return raw
    return []


def _button_template_effective_url(tpl: dict) -> str:
    if not isinstance(tpl, dict):
        return ""
    url = str(tpl.get("buttonURL") or "").strip()
    if url:
        return url
    pattern = str(tpl.get("pattern") or "").strip()
    if pattern:
        return f"location/{pattern}/press"
    return ""


def _get_button_template_labels_by_url() -> dict[str, str]:
    path = utils.get_project_path("button_templates.json")
    try:
        mtime = path.stat().st_mtime
    except Exception:
        mtime = None

    if mtime is not None and _button_templates_cache.get("mtime") == mtime:
        try:
            return dict(_button_templates_cache.get("labels_by_url") or {})
        except Exception:
            return {}

    labels: dict[str, str] = {}
    try:
        for tpl in _read_button_templates_any():
            if not isinstance(tpl, dict):
                continue
            url = _button_template_effective_url(tpl)
            if not url:
                continue
            label = str(tpl.get("label") or "").strip()
            if label:
                labels[url] = label
    except Exception:
        labels = {}

    _button_templates_cache["mtime"] = mtime
    _button_templates_cache["labels_by_url"] = labels
    return dict(labels)


def _resolve_trigger_display_name(trigger) -> str:
    try:
        n = str(getattr(trigger, "name", "") or "").strip()
    except Exception:
        n = ""
    if n:
        return n

    action_type = str(getattr(trigger, "actionType", "companion") or "companion").lower()
    if action_type in ("videohub_preset", "routing_preset"):
        return f"{'VideoHub Preset' if action_type == 'videohub_preset' else 'Routing Presets'}: {(getattr(trigger, 'preset_action', None) or {}).get('preset', '')}"
    if action_type == "api":
        api = getattr(trigger, "api", None)
        if isinstance(api, dict):
            return str(api.get("path") or "").strip()
        return "API"
    if action_type == "timer":
        timer = getattr(trigger, "timer", None)
        if isinstance(timer, dict):
            try:
                preset = int(timer.get("preset"))
            except Exception:
                preset = None
            time_str = str(timer.get("time") or "").strip()
            apply_now = bool(timer.get("apply", False))
            if preset is not None:
                extra = f" -> {time_str}" if time_str else ""
                apply_suffix = " (apply)" if apply_now else ""
                return f"Timer preset #{preset}{extra}{apply_suffix}"
        return "Timer preset"
    if action_type == "atem_audio":
        action = getattr(trigger, "atem_audio", None)
        if isinstance(action, dict):
            return f"ATEM Audio: {action.get('source_id', '')} {action.get('operation', '')}".strip()
        return "ATEM Audio"

    url = str(getattr(trigger, "buttonURL", "") or "").strip()
    labels = _get_button_template_labels_by_url()
    return str(labels.get(url) or url or "").strip()


class ClockScheduler:
    def __init__(
        self,
        events_file: str = storage.DEFAULT_EVENTS_FILE,
        poll_interval: float = 1.0,
        *,
        debug: bool = False,
        internal_action_executor: Callable[[dict, TriggerJob | None], bool] | None = None,
    ) -> None:
        self.events_file = events_file
        self.poll_interval = poll_interval
        self.debug = debug
        self._internal_action_executor = internal_action_executor

        self._cv = threading.Condition()
        self._stop = threading.Event()
        self._reload_needed = True

        self._heap: List[TriggerJob] = []
        self._loaded_events = False
        self._last_mtime: Optional[float] = None
        # track config.json mtime so we can react to config changes at runtime
        self._last_config_mtime: Optional[float] = None

        # Companion client from shared utils
        self.c = utils.get_companion()
        # track last-known companion connectivity to avoid noisy prints
        self._companion_down = False
        # Track next-job alerts to avoid repeating threshold notices
        self._next_due = None
        self._announced_thresholds = set()
        self._running = threading.Event()
        self._watch_thread: threading.Thread | None = None
        self._started_at: datetime | None = None
        self._last_tick_at: datetime | None = None
        self._last_trigger_at: datetime | None = None
        self._last_trigger_due: datetime | None = None
        self._last_trigger_event: str | None = None
        self._last_trigger_success: bool | None = None
        self._last_error: str | None = None
        self._last_watch_error: str | None = None
        self._last_watch_error_log_at = 0.0

    def set_internal_action_executor(
        self,
        executor: Callable[[dict, TriggerJob | None], bool] | None,
    ) -> None:
        """Install the Web UI's private in-process action dispatcher."""
        self._internal_action_executor = executor

    def _dbg(self, msg: str) -> None:
        if self.debug:
            print(f"[DEBUG {datetime.now().strftime('%H:%M:%S')}] {msg}")

    def _refresh_debug_dynamic(self) -> None:
        # Reload config from disk if it changed so edits to config.json take
        # effect without restarting the scheduler. Then refresh the dynamic
        # debug setting from shared utils.
        try:
            utils.reload_config()
        except Exception:
            pass

        try:
            new_debug = bool(utils.get_debug())
        except Exception:
            new_debug = False

        if new_debug != self.debug:
            # Print a single-line notice about the change (useful to operators)
            print(f"[DEBUG] Dynamic debug set to {new_debug}")
            self.debug = new_debug

        # Also refresh the companion client reference and propagate debug
        try:
            self.c = utils.get_companion()
            if self.c is not None:
                try:
                    self.c.debug = self.debug
                except Exception:
                    pass
        except Exception:
            pass

    def start(self) -> None:
        if self._running.is_set():
            raise RuntimeError("scheduler is already running")
        self._stop.clear()
        self._started_at = datetime.now()
        self._dbg(f"Scheduler starting (file={self.events_file}, poll={self.poll_interval}s)")

        # Startup efficiency: the scheduler does one intentional initial load
        # (via `_reload_needed = True`). Seed the mtimes BEFORE the watcher
        # starts so the first watcher iteration doesn't also flag both files
        # as "changed" and cause extra reloads.
        try:
            self._last_mtime = os.path.getmtime(self.events_file)
        except FileNotFoundError:
            self._last_mtime = None
        except Exception:
            # Best-effort; leave as-is
            pass

        try:
            self._last_config_mtime = os.path.getmtime(utils.CONFIG_FILE)
        except FileNotFoundError:
            self._last_config_mtime = None
        except Exception:
            pass

        self._watch_thread = threading.Thread(
            target=self._watch_file,
            name="tdeck-calendar-file-watcher",
            daemon=True,
        )
        self._watch_thread.start()
        self._running.set()
        try:
            self._run_forever()
        except Exception as exc:
            self._last_error = f"{type(exc).__name__}: {exc}"
            logger.exception("Calendar scheduler worker stopped unexpectedly")
            raise
        finally:
            self._running.clear()

    def stop(self) -> None:
        self._stop.set()
        with self._cv:
            self._cv.notify_all()
        self._dbg("Scheduler stopped")

    @staticmethod
    def _format_status_time(value: datetime | None) -> str | None:
        return value.isoformat(timespec="seconds") if value is not None else None

    def status(self) -> dict:
        with self._cv:
            next_job = self._heap[0] if self._heap else None
            queued = len(self._heap)
        return {
            "pid": os.getpid(),
            "running": self._running.is_set() and not self._stop.is_set(),
            "watcher_alive": bool(self._watch_thread and self._watch_thread.is_alive()),
            "started_at": self._format_status_time(self._started_at),
            "last_tick_at": self._format_status_time(self._last_tick_at),
            "last_trigger_at": self._format_status_time(self._last_trigger_at),
            "last_trigger_due": self._format_status_time(self._last_trigger_due),
            "last_trigger_event": self._last_trigger_event,
            "last_trigger_success": self._last_trigger_success,
            "next_trigger_due": self._format_status_time(getattr(next_job, "due", None)),
            "next_trigger_event": getattr(getattr(next_job, "event", None), "name", None),
            "queued_triggers": queued,
            "events_file": str(self.events_file),
            "poll_interval_seconds": self.poll_interval,
            "companion_health": bool(self.c is not None and getattr(self.c, "connected", False)),
            "reload_pending": bool(self._reload_needed),
            "last_error": self._last_error,
            "last_watcher_error": self._last_watch_error,
        }

    def _watch_file(self) -> None:
        while not self._stop.is_set():
            try:
                self._watch_once()
                self._last_watch_error = None
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                now_mono = t.monotonic()
                if error != self._last_watch_error or (now_mono - self._last_watch_error_log_at) >= 60.0:
                    logger.exception("Calendar scheduler file watcher error; will retry")
                    self._last_watch_error_log_at = now_mono
                self._last_watch_error = error
            self._stop.wait(max(0.05, self.poll_interval))

    def _watch_once(self) -> None:
        try:
            mtime = os.path.getmtime(self.events_file)
        except FileNotFoundError:
            mtime = None

        # detect changes to the events file
        if mtime != self._last_mtime:
            self._last_mtime = mtime
            with self._cv:
                self._reload_needed = True
                self._cv.notify()
            self._dbg("Detected change in events file; scheduling reload")

        # detect changes to the config file and reload runtime config
        try:
            cfg_mtime = os.path.getmtime(utils.CONFIG_FILE)
        except FileNotFoundError:
            cfg_mtime = None

        if cfg_mtime != self._last_config_mtime:
            # update stored mtime first to avoid repeated reloads
            self._last_config_mtime = cfg_mtime
            # Best-effort reload. Note: in this process, config.json may
            # have already been reloaded elsewhere (e.g., web UI save), in
            # which case reload_config() can return False even though the
            # file changed. We still must react to the new config values.
            try:
                utils.reload_config()
            except Exception:
                pass

            # Pull new companion client and dynamic debug immediately
            try:
                self.c = utils.get_companion()
                new_debug = bool(utils.get_debug())
                if new_debug != self.debug:
                    print(f"[DEBUG] Dynamic debug set to {new_debug}")
                    self.debug = new_debug
                    try:
                        if self.c is not None:
                            self.c.debug = self.debug
                    except Exception:
                        pass
            except Exception:
                pass

            # If events filename changed in config, adopt it and force reload
            try:
                cfg = utils.get_config()
                new_events = cfg.get("EVENTS_FILE", self.events_file)
                if new_events != self.events_file:
                    self._dbg(f"Config changed EVENTS_FILE: '{self.events_file}' -> '{new_events}'")
                    self.events_file = new_events
                    # force events-file mtime refresh so loader picks up the file
                    self._last_mtime = None
            except Exception:
                pass

            with self._cv:
                self._reload_needed = True
                self._cv.notify()
            self._dbg("Detected change in config file; scheduling reload")

    def _rebuild_schedule(self) -> None:
        now = datetime.now()
        loaded = storage.load_events_safe(self.events_file)
        # Always show a short feedback message when the events file is reloaded
        # so operators get confirmation even when debug is disabled.
        print(f"[CLOCK] Reloaded events file: {len(loaded)} event(s)")
        self._dbg(f"(debug) detailed reload: {len(loaded)} event(s) loaded from {self.events_file}")

        heap: list[TriggerJob] = []
        for ev in loaded:
            if not getattr(ev, "active", True):
                if self.debug:
                    self._dbg(f"Skipping inactive event '{ev.name}'")
                continue

            occ = next_weekly_occurrence(ev, now)
            if occ is not None:
                push_triggers_for_occurrence(heap, ev, occ, now)

        heapq.heapify(heap)
        self._heap = heap
        self._loaded_events = True
        # Persist a concise snapshot of upcoming triggers so external CLI
        # processes can inspect the scheduled jobs even when running in a
        # different process (background scheduler). Write atomically.
        try:
            out = []

            now = datetime.now()
            for job in sorted(self._heap):
                action_type = str(getattr(job.trigger, "actionType", "companion") or "companion").lower()
                api = getattr(job.trigger, "api", None)
                timer = getattr(job.trigger, "timer", None)
                name = _resolve_trigger_display_name(job.trigger)
                out.append(
                    {
                        "due": job.due.strftime("%Y-%m-%d %H:%M:%S"),
                        "seconds_until": int((job.due - now).total_seconds()),
                        "event": job.event.name,
                        "event_id": getattr(job.event, "id", None),
                        "trigger_index": job.trigger_index,
                        "offset_min": getattr(job.trigger, "offset_minutes", 0),
                        "name": name,
                        "actionType": action_type,
                        "url": job.trigger.buttonURL,
                        "api": api if isinstance(api, dict) else None,
                        "timer": timer if isinstance(timer, dict) else None,
                        "preset_action": getattr(job.trigger, "preset_action", None),
                    }
                )

            path = utils.get_project_path("calendar_triggers.json")
            tmp = path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(out, f, indent=2)
            tmp.replace(path)
        except Exception:
            pass
        if self.debug:
            upcoming = sorted(self._heap)
            self._dbg(f"Scheduled {len(upcoming)} trigger(s)")
            for i, job in enumerate(upcoming[:20]):
                action_type = str(getattr(job.trigger, "actionType", "companion") or "companion").lower()
                api = getattr(job.trigger, "api", None) if action_type == "api" else None
                timer = getattr(job.trigger, "timer", None) if action_type == "timer" else None
                api_desc = ""
                if isinstance(api, dict):
                    api_desc = f" | api={str(api.get('method') or '').upper()} {api.get('path') or ''}"
                timer_desc = ""
                if isinstance(timer, dict):
                    timer_desc = (
                        f" | timer preset={timer.get('preset')} time={timer.get('time')} "
                        f"apply={bool(timer.get('apply', False))}"
                    )
                self._dbg(
                    f"#{i+1:02d} due={job.due.strftime('%Y-%m-%d %H:%M:%S')} | "
                    f"event=#{getattr(job.event,'id',None)} '{job.event.name}' | offset={getattr(job.trigger, 'offset_minutes', 0)}min | url='{job.trigger.buttonURL}'"
                    + (api_desc if action_type == "api" else "")
                    + (timer_desc if action_type == "timer" else "")
                )

    def _execute_internal_api_action(self, api: dict, job: TriggerJob | None = None) -> bool:
        try:
            cfg = utils.get_config() or {}
        except Exception:
            cfg = {}

        try:
            port = int(cfg.get("webserver_port", 5000))
        except Exception:
            port = 5000

        # Internal API calls may legitimately take a few seconds (e.g. ProPresenter
        # legacy timer sequences include waits). Allow a configurable timeout.
        try:
            timeout_s = float(
                cfg.get(
                    "internal_api_timeout_seconds",
                    cfg.get("scheduler_internal_api_timeout_seconds", 10.0),
                )
            )
        except Exception:
            timeout_s = 10.0
        timeout_s = max(1.0, min(timeout_s, 60.0))

        method = str(api.get("method") or "POST").strip().upper()
        path = str(api.get("path") or "").strip()
        body = api.get("body")

        # If the request body is an object, inject event context so endpoints
        # can resolve values relative to the event start time.
        if isinstance(body, dict) and job is not None:
            try:
                injected = dict(body)
                injected.setdefault('event_start', getattr(job, 'occurrence', None).isoformat() if getattr(job, 'occurrence', None) else None)
                injected.setdefault('event_due', getattr(job, 'due', None).isoformat() if getattr(job, 'due', None) else None)
                injected.setdefault('event_id', getattr(getattr(job, 'event', None), 'id', None))
                injected.setdefault('event_name', getattr(getattr(job, 'event', None), 'name', None))
                body = injected
            except Exception:
                pass

        if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
            return False

        # Guardrails: only allow internal API calls to our own /api/* routes.
        if '://' in path:
            return False

        if path.startswith('/api/'):
            path_norm = path
        elif path.startswith('/'):
            path_norm = '/api' + path
        else:
            path_norm = '/api/' + path.lstrip('/')

        if not path_norm.startswith('/api/'):
            return False

        internal_action = {"method": method, "path": path_norm}
        if body is not None:
            internal_action["body"] = body

        # The normal TDeck runtime injects a private in-process dispatcher.
        # It reaches the same route validation without creating a network
        # request or bearer credential that another process could reuse.
        if self._internal_action_executor is not None:
            try:
                return bool(self._internal_action_executor(internal_action, job))
            except Exception as exc:
                if self.debug:
                    self._dbg(f"Internal action dispatcher failed: {method} {path_norm} err={exc}")
                return False

        # A standalone scheduler is a separate process and therefore remains
        # an external API client. Keep the authenticated HTTP fallback for the
        # recovery CLI, but never treat loopback by itself as authorization.
        url = f"http://127.0.0.1:{port}{path_norm}"
        headers = {}
        internal_token = str(os.environ.get("TDECK_INTERNAL_API_TOKEN") or "").strip()
        if internal_token:
            headers["Authorization"] = f"Bearer {internal_token}"

        try:
            if method == "GET":
                resp = requests.request(method, url, headers=headers, timeout=timeout_s)
            else:
                resp = requests.request(method, url, json=body if body is not None else None, headers=headers, timeout=timeout_s)

            ok = 200 <= int(resp.status_code) < 300
            if not ok and self.debug:
                try:
                    snippet = (resp.text or '').strip().replace('\n', ' ')
                    if len(snippet) > 300:
                        snippet = snippet[:300] + '...'
                    self._dbg(f"Internal API non-2xx: {resp.status_code} {method} {path_norm} resp='{snippet}'")
                except Exception:
                    pass
            return ok
        except Exception as e:
            if self.debug:
                try:
                    self._dbg(f"Internal API exception: {method} {path_norm} err={e}")
                except Exception:
                    pass
            return False

    def _handle_trigger(self, job: TriggerJob) -> bool:
        action_type = str(getattr(job.trigger, "actionType", "companion") or "companion").lower()
        name = _resolve_trigger_display_name(job.trigger)
        if action_type in ("videohub_preset", "routing_preset"):
            selection = getattr(job.trigger, "preset_action", None) or {}
            if action_type == "videohub_preset":
                if (not isinstance(selection, dict) or set(selection) != {'preset'}
                        or type(selection.get('preset')) is not int or selection['preset'] < 1):
                    return False
                if self._internal_action_executor is not None:
                    ok = bool(self._internal_action_executor(
                        {"actionType": "videohub_preset", "preset_action": dict(selection)}, job))
                else:
                    # Separate-process recovery retains ordinary token authority,
                    # never the private typed image capability.
                    ok = self._execute_internal_api_action({
                        "method": "POST", "path": f"/api/videohub/presets/{selection['preset']}/apply"}, job)
            else:
                # This capability is deliberately unavailable through HTTP or
                # generic API triggers. Only a typed scheduler job can invoke it.
                ok = bool(self._internal_action_executor and self._internal_action_executor(
                    {"actionType": "routing_preset", "preset_action": dict(selection)}, job))
            _activity_log_scheduler_event(
                action="scheduler.trigger." + action_type,
                summary=f"Scheduled {action_type.replace('_', ' ')} {'accepted' if ok else 'failed'} for '{job.event.name}'",
                status=("info" if action_type == "videohub_preset" else "success") if ok else "failure",
                job=job, details=selection)
            return ok
        if action_type == "api":
            api = getattr(job.trigger, "api", None)
            m = str((api or {}).get("method") or "POST").upper() if isinstance(api, dict) else "POST"
            p = str((api or {}).get("path") or "") if isinstance(api, dict) else ""
            print(
                f"[TRIGGER] {job.due} | Event=#{getattr(job.event,'id',None)} '{job.event.name}' | "
                f"name='{name}' | offset={getattr(job.trigger, 'offset_minutes', 0)}min | api={m} {p}"
            )
        elif action_type == "timer":
            timer = getattr(job.trigger, "timer", None)
            preset = (timer or {}).get("preset") if isinstance(timer, dict) else None
            time_str = (timer or {}).get("time") if isinstance(timer, dict) else None
            apply_now = bool((timer or {}).get("apply", False)) if isinstance(timer, dict) else False
            print(
                f"[TRIGGER] {job.due} | Event=#{getattr(job.event,'id',None)} '{job.event.name}' | "
                f"name='{name}' | offset={getattr(job.trigger, 'offset_minutes', 0)}min | timer preset={preset} time={time_str} "
                f"apply={apply_now}"
            )
        elif action_type == "atem_audio":
            action = getattr(job.trigger, "atem_audio", None) or {}
            print(
                f"[TRIGGER] {job.due} | Event=#{getattr(job.event,'id',None)} '{job.event.name}' | "
                f"name='{name}' | offset={getattr(job.trigger, 'offset_minutes', 0)}min | "
                f"ATEM audio source={action.get('source_id')} operation={action.get('operation')}"
            )
        else:
            print(
                f"[TRIGGER] {job.due} | Event=#{getattr(job.event,'id',None)} '{job.event.name}' | "
                f"name='{name}' | offset={getattr(job.trigger, 'offset_minutes', 0)}min | url='{job.trigger.buttonURL}'"
            )

        if action_type == "api":
            api = getattr(job.trigger, "api", None)
            ok = self._execute_internal_api_action(api if isinstance(api, dict) else {}, job)
            if ok:
                logger.info(
                    f"API {str((api or {}).get('method') or 'POST').upper()} {str((api or {}).get('path') or '')} OK | "
                    f"event=#{getattr(job.event,'id',None)} '{job.event.name}' | due={job.due}"
                )
                _activity_log_scheduler_event(
                    action="scheduler.trigger.api",
                    summary=f"Scheduled event trigger ran API action for '{job.event.name}'",
                    status="success",
                    job=job,
                    details={
                        "method": str((api or {}).get("method") or "POST").upper(),
                        "path": str((api or {}).get("path") or ""),
                    },
                )
                self._dbg("Internal API action -> OK")
            else:
                print(f"[ACTION] Internal API action failed at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}; see calendar.log")
                logger.error(
                    f"API {str((api or {}).get('method') or 'POST').upper()} {str((api or {}).get('path') or '')} FAIL | "
                    f"event=#{getattr(job.event,'id',None)} '{job.event.name}' | due={job.due}"
                )
                _activity_log_scheduler_event(
                    action="scheduler.trigger.api",
                    summary=f"Scheduled event trigger API action failed for '{job.event.name}'",
                    status="failure",
                    job=job,
                    details={
                        "method": str((api or {}).get("method") or "POST").upper(),
                        "path": str((api or {}).get("path") or ""),
                    },
                )
                self._dbg("Internal API action -> FAIL")
            return ok
        if action_type == "timer":
            timer = getattr(job.trigger, "timer", None)
            if not isinstance(timer, dict):
                print(f"[ACTION] Timer action invalid at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}; see calendar.log")
                logger.error(
                    f"TIMER action invalid payload | event=#{getattr(job.event,'id',None)} "
                    f"'{job.event.name}' | due={job.due}"
                )
                _activity_log_scheduler_event(
                    action="scheduler.trigger.timer",
                    summary=f"Scheduled event trigger has invalid timer action for '{job.event.name}'",
                    status="failure",
                    job=job,
                    details={"error": "invalid timer payload"},
                )
                self._dbg("Timer action -> FAIL (invalid payload)")
                return False
            body = dict(timer)
            body["action"] = "update_preset"
            api_action = {"method": "POST", "path": "/api/timers/mutate", "body": body}
            ok = self._execute_internal_api_action(api_action, job)
            if ok:
                logger.info(
                    f"TIMER preset={timer.get('preset')} time={timer.get('time')} "
                    f"apply={bool(timer.get('apply', False))} OK | "
                    f"event=#{getattr(job.event,'id',None)} '{job.event.name}' | due={job.due}"
                )
                _activity_log_scheduler_event(
                    action="scheduler.trigger.timer",
                    summary=f"Scheduled event trigger updated timer preset for '{job.event.name}'",
                    status="success",
                    job=job,
                    details={
                        "preset": timer.get("preset"),
                        "time": timer.get("time"),
                        "apply": bool(timer.get("apply", False)),
                    },
                )
                self._dbg("Timer action -> OK")
            else:
                print(f"[ACTION] Timer action failed at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}; see calendar.log")
                logger.error(
                    f"TIMER preset={timer.get('preset')} time={timer.get('time')} "
                    f"apply={bool(timer.get('apply', False))} FAIL | "
                    f"event=#{getattr(job.event,'id',None)} '{job.event.name}' | due={job.due}"
                )
                _activity_log_scheduler_event(
                    action="scheduler.trigger.timer",
                    summary=f"Scheduled event trigger timer action failed for '{job.event.name}'",
                    status="failure",
                    job=job,
                    details={
                        "preset": timer.get("preset"),
                        "time": timer.get("time"),
                        "apply": bool(timer.get("apply", False)),
                    },
                )
                self._dbg("Timer action -> FAIL")
            return ok
        if action_type == "atem_audio":
            action = getattr(job.trigger, "atem_audio", None)
            if not isinstance(action, dict):
                return False
            return self._execute_internal_api_action({
                "method": "POST",
                "path": "/api/atem/audio/action",
                "body": dict(action),
            }, job)

        # A prior health probe is only advisory. Always attempt the scheduled
        # POST when a client exists; otherwise a transient GET failure can make
        # us permanently discard a trigger that Companion was ready to accept.
        if self.c is not None:
            ok = self.c.post_command(job.trigger.buttonURL)
            if ok:
                # Companion is reachable; if it was previously down, notify recovery
                if self._companion_down:
                    print(f"[COMPANION] Companion reconnected at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
                    logger.info("Companion reconnected")
                    self._companion_down = False

                logger.info(f"POST {job.trigger.buttonURL} OK | event=#{getattr(job.event,'id',None)} '{job.event.name}' | due={job.due}")
                _activity_log_scheduler_event(
                    action="scheduler.trigger.companion",
                    summary=f"Scheduled event trigger pressed Companion button for '{job.event.name}'",
                    status="success",
                    job=job,
                    details={"button_url": job.trigger.buttonURL},
                )
                self._dbg(f"Companion POST '{job.trigger.buttonURL}' -> OK")
            else:
                # POST failed: mark as down and print a short summary to stdout
                if not self._companion_down:
                    print(f"[COMPANION] Companion appears unreachable (POST failed) at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}; see calendar.log")
                    logger.warning("Companion POST failed; marking as down")
                    self._companion_down = True

                logger.error(f"POST {job.trigger.buttonURL} FAIL | event=#{getattr(job.event,'id',None)} '{job.event.name}' | due={job.due}")
                _activity_log_scheduler_event(
                    action="scheduler.trigger.companion",
                    summary=f"Scheduled event trigger Companion press failed for '{job.event.name}'",
                    status="failure",
                    job=job,
                    details={"button_url": job.trigger.buttonURL},
                )
                self._dbg(f"Companion POST '{job.trigger.buttonURL}' -> FAIL")
            return ok
        else:
            # Companion not connected: print a short summary once and log it
            if not self._companion_down:
                print(f"[COMPANION] Companion not connected at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}; scheduled POST skipped; see calendar.log")
                logger.warning(f"Companion not connected; would POST {job.trigger.buttonURL} | event=#{getattr(job.event,'id',None)} '{job.event.name}' | due={job.due}")
                self._companion_down = True

            _activity_log_scheduler_event(
                action="scheduler.trigger.companion",
                summary=f"Scheduled event trigger skipped Companion press for '{job.event.name}'",
                status="warning",
                job=job,
                details={"button_url": job.trigger.buttonURL, "error": "companion_not_connected"},
            )

            self._dbg("Companion not connected; skipping POST")
            return False

    def _fire_due_jobs(self, *, now: datetime | None = None) -> int:
        """Fire all jobs due at ``now`` and leave future jobs queued.

        Supplying ``now`` makes the queue behavior deterministic for tests. In
        normal operation time is re-read between jobs so slow actions cannot
        leave another now-due job waiting for the next scheduler tick.
        """

        fired = 0
        schedule_changed = False
        while not self._stop.is_set():
            current = now if now is not None else datetime.now()
            with self._cv:
                if self._reload_needed or not self._heap:
                    break
                job = self._heap[0]
                if job.due > current:
                    break
                heapq.heappop(self._heap)

            trigger_success = False
            admitted = False
            try:
                with storage.event_lock:
                    if self._loaded_events:
                        current_events = storage.load_events(self.events_file)
                        saved = next((event for event in current_events if event.id == job.event.id), None)
                        valid = bool(saved and saved.active and saved.occurs_on(job.occurrence.date())
                                     and saved.time == job.occurrence.time()
                                     and any(trigger.to_dict() == job.trigger.to_dict() for trigger in saved.times))
                        if not valid:
                            schedule_changed = True
                            continue
                    admitted = True
                    trigger_success = bool(self._handle_trigger(job))
            except Exception as exc:
                self._last_error = f"Trigger handler {type(exc).__name__}: {exc}"
                logger.exception(
                    "Calendar trigger handler error | event=#%s '%s' | due=%s",
                    getattr(job.event, "id", None),
                    getattr(job.event, "name", ""),
                    job.due,
                )
                print(f"[CLOCK] Trigger handler error: {exc}")
            finally:
                if admitted:
                    fired += 1
                    self._last_trigger_at = datetime.now()
                    self._last_trigger_due = job.due
                    self._last_trigger_event = str(getattr(job.event, "name", "") or "")
                    self._last_trigger_success = trigger_success

            if self.debug:
                with self._cv:
                    if self._heap:
                        nxt = self._heap[0]
                        comparison_now = now if now is not None else datetime.now()
                        secs = (nxt.due - comparison_now).total_seconds()
                        if secs > 0:
                            print(
                                f"[NEXT] Next trigger in {int(secs)}s at "
                                f"{nxt.due.strftime('%Y-%m-%d %H:%M:%S')} for '{nxt.event.name}'"
                            )
                            self._next_due = getattr(nxt, "due", None)
                            self._announced_thresholds.clear()
                    else:
                        self._next_due = None
                        self._announced_thresholds.clear()

            if job.event.repeating:
                try:
                    # Reschedule only after all triggers for this occurrence
                    # have been removed from the queue.
                    with self._cv:
                        still_pending = any(
                            queued.event is job.event and queued.occurrence == job.occurrence
                            for queued in self._heap
                        )
                    if not still_pending:
                        # Every queued trigger for this occurrence has fired,
                        # so the next occurrence is unambiguously one week
                        # later. Asking next_weekly_occurrence() relative to
                        # event start + 1 second is incorrect when the event has
                        # AFTER triggers: it can return this same occurrence,
                        # after which every cue is filtered as already due and
                        # the event vanishes.
                        comparison_now = now if now is not None else datetime.now()
                        next_occ = next_weekly_occurrence(
                            job.event, max(comparison_now, job.occurrence + timedelta(days=7) - timedelta(seconds=1)))
                        if next_occ is None:
                            continue
                        with self._cv:
                            push_triggers_for_occurrence(
                                self._heap,
                                job.event,
                                next_occ,
                                comparison_now,
                            )
                            heapq.heapify(self._heap)
                        self._dbg(
                            f"Rescheduled weekly event #{getattr(job.event,'id',None)} "
                            f"'{job.event.name}' for {next_occ.strftime('%Y-%m-%d %H:%M:%S')}"
                        )
                except Exception as exc:
                    self._last_error = f"Trigger reschedule {type(exc).__name__}: {exc}"
                    logger.exception(
                        "Calendar repeating event reschedule failed | event=#%s '%s'",
                        getattr(job.event, "id", None),
                        getattr(job.event, "name", ""),
                    )

        if schedule_changed:
            # Drain independently valid same-time jobs before rebuilding: a skipped
            # series must not discard a special event whose cue is already due.
            with self._cv:
                self._reload_needed = True
                self._cv.notify_all()
        return fired

    def _run_forever(self) -> None:
        while not self._stop.is_set():
            self._last_tick_at = datetime.now()
            # Refresh dynamic debug/companion state each loop so runtime changes apply quickly
            self._refresh_debug_dynamic()
            # Rebuild schedule if needed
            with self._cv:
                if self._reload_needed:
                    try:
                        self._rebuild_schedule()
                        self._reload_needed = False
                    except Exception as exc:
                        self._last_error = f"Schedule reload {type(exc).__name__}: {exc}"
                        logger.exception("Calendar scheduler failed to reload events")
                        print(f"[CLOCK] Failed to reload events: {exc}")
                        self._cv.wait(timeout=1.0)
                        continue

                if not self._heap:
                    self._cv.wait(timeout=1.0)
                    continue

                next_job = self._heap[0]
                current = datetime.now()
                seconds = (next_job.due - current).total_seconds()

                timeout = max(0.0, min(seconds, 1.0))
                if self.debug and seconds > 0:
                    if self._next_due is None or self._next_due != getattr(next_job, "due", None):
                        self._next_due = getattr(next_job, "due", None)
                        self._announced_thresholds.clear()

                    for threshold in (30, 15, 5):
                        if seconds <= threshold and threshold not in self._announced_thresholds:
                            print(
                                f"[ALERT] {int(seconds)}s until next trigger at "
                                f"{next_job.due.strftime('%Y-%m-%d %H:%M:%S')} for "
                                f"#{getattr(next_job.event,'id',None)} '{next_job.event.name}'"
                            )
                            self._announced_thresholds.add(threshold)
                self._cv.wait(timeout=timeout)

                if self._reload_needed:
                    continue

            # Fire due jobs outside the condition lock.
            self._fire_due_jobs()


# Helper scheduling functions


def next_weekly_occurrence(event: Event, now: datetime) -> Optional[datetime]:
    def _has_future_trigger(occurrence: datetime) -> bool:
        # A trigger is still pending if its computed due time is in the future.
        for trig in getattr(event, "times", []):
            try:
                if not bool(getattr(trig, "enabled", True)):
                    continue
            except Exception:
                pass
            due = (occurrence + timedelta(minutes=getattr(trig, "offset_minutes", 0))).replace(microsecond=0)
            if due > now:
                return True
        return False

    if not event.active:
        return None
    base = datetime.combine(event.date, event.time)

    if not event.repeating:
        if not event.occurs_on(event.date):
            return None
        # Non-repeating events can still have AFTER triggers pending even if the
        # base event time is already in the past.
        if base > now:
            return base
        return base if _has_future_trigger(base) else None

    # Repeating weekly: prefer the most recent occurrence (including today)
    # if it still has future trigger(s) pending; otherwise schedule the next.
    target_weekday = event.day.value - 1

    # First possible occurrence on/after the configured start date.
    first_date = event.date + timedelta(days=(target_weekday - event.date.weekday()) % 7)
    first_occ = datetime.combine(first_date, event.time)

    # Most recent occurrence on/before today.
    today = now.date()
    days_back = (today.weekday() - target_weekday) % 7
    last_date = today - timedelta(days=days_back)
    if last_date < first_date:
        last_date = first_date
    last_occ = datetime.combine(last_date, event.time)

    candidate = last_occ
    if candidate <= now and not _has_future_trigger(candidate):
        candidate += timedelta(days=7)
    # Finite saved exceptions; move beyond each skipped week without a fixed horizon.
    while not event.occurs_on(candidate.date()):
        if event.end_date is not None and candidate.date() > event.end_date:
            return None
        try:
            candidate += timedelta(days=7)
        except OverflowError:
            return None
    return candidate


def push_triggers_for_occurrence(
    heap: List[TriggerJob],
    event: Event,
    occurrence: datetime,
    now: datetime,
) -> None:
    if not event.active or not event.occurs_on(occurrence.date()):
        return
    for idx, trig in enumerate(event.times):
        try:
            if not bool(getattr(trig, "enabled", True)):
                continue
        except Exception:
            pass
        due = (occurrence + timedelta(minutes=getattr(trig, "offset_minutes", 0))).replace(microsecond=0)
        if due > now:
            heapq.heappush(heap, TriggerJob(due, event, occurrence, idx, trig))



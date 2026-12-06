"""Serialized, user-requested image display through ATEM and VideoHub.

Fresh VideoHub reads must contain device-reported port counts and every route;
the ordinary UI snapshot (which can include fallback ports) is not suitable.
Injected hardware callbacks must use bounded I/O timeouts. The routing lock is
held until those callbacks return, including errors, so a timed-out write cannot
outlive its reservation. Nothing runs on construction, startup or reconnect.
"""

from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import contextmanager

from atem_media import BusyError, validate_media_config
from media_player_usage import PLAYER_USAGE


VIDEO_ROUTING_LOCK = threading.Lock()
DISPLAY_TIMEOUT = 200.0
_TERMINAL = {"succeeded", "failed", "confirmation_required"}
_MESSAGES = {
    "queued": "Preparing your image…",
    "preparing": "Preparing your image…",
    "loading": "Loading your image…",
    "routing": "Displaying your image…",
    "succeeded": "Image displayed successfully.",
    "confirmation_required": "Confirm the other outputs before displaying this image.",
}


@contextmanager
def video_routing_guard():
    """Reserve VideoHub writes without making an HTTP request wait."""
    if not VIDEO_ROUTING_LOCK.acquire(blocking=False):
        raise BusyError("An image or route is being applied. Please wait for it to finish.")
    try:
        yield
    finally:
        VIDEO_ROUTING_LOCK.release()


def _port(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"{label} must be a positive whole number")
    try:
        result = int(value)
    except ValueError:
        raise ValueError(f"{label} must be a positive whole number") from None
    if result < 1:
        raise ValueError(f"{label} must be a positive whole number")
    return result


def _strict_state(state):
    if not isinstance(state, dict):
        raise ValueError("VideoHub did not return a fresh routing state")
    # Counts are deliberately required: inferring them from labels/routes could
    # silently omit a real output or authorize a phantom fallback output.
    inputs = _port(state.get("input_count"), "VideoHub input count")
    outputs = _port(state.get("output_count"), "VideoHub output count")
    routes = state.get("routing")
    if (state.get("stale") or state.get("refreshing") or state.get("error")
            or state.get("configured") is False or state.get("ok") is False
            or not isinstance(routes, list) or len(routes) != outputs):
        raise ValueError("VideoHub did not confirm every output route")
    routes = [_port(source, "VideoHub routed input") for source in routes]
    if any(source > inputs for source in routes):
        raise ValueError("VideoHub returned a route outside its input count")
    return {"input_count": inputs, "output_count": outputs, "routing": routes}


def _configuration(cfg):
    normalized = validate_media_config(cfg)
    if not normalized["atem_media_enabled"]:
        raise ValueError("Image display is not enabled. Ask an administrator to finish Media setup.")
    destinations = []
    inputs = set()
    for item in normalized["atem_media_destinations"]:
        if item.get("videohub_input") is None:
            continue  # Existing players may remain available for Config testing.
        source = _port(item.get("videohub_input"), "VideoHub input")
        if source in inputs:
            raise ValueError("Media destinations must have distinct VideoHub inputs")
        inputs.add(source)
        destinations.append({**item, "videohub_input": source})
    if not destinations:
        raise ValueError("Image display is not configured. Ask an administrator to finish Media setup.")
    return normalized, destinations


class _DisplayFailure(RuntimeError):
    def __init__(self, message, detail):
        super().__init__(detail)
        self.public_message = message


class MediaRoutingManager:
    """One asynchronous display job, with at most 32 recent job records.

    read_videohub() -> {input_count, output_count, routing: [1-based inputs]}.
    route_videohub(output, input) writes and verifies using 1-based port numbers.
    get_media_manager() returns the shared ATEM manager, whose load callback must
    report success only after the still and player selection are confirmed.
    ATEM output routing is managed manually outside TDeck.
    """

    def __init__(self, *, get_config, get_media_manager, read_videohub,
                 route_videohub, job_timeout=DISPLAY_TIMEOUT, player_usage=None):
        self._get_config = get_config
        self._get_media_manager = get_media_manager
        self._read_videohub = read_videohub
        self._route_videohub = route_videohub
        self._job_timeout = float(job_timeout)
        self._player_usage = player_usage if player_usage is not None else PLAYER_USAGE
        if not 0 < self._job_timeout <= DISPLAY_TIMEOUT:
            raise ValueError("Display timeout must be greater than zero and at most 200 seconds")
        self._lock = threading.RLock()
        self._jobs = OrderedDict()
        self._active_id = None

    def display(self, media_id, output, allowed_inputs=None, on_complete=None, *, allow_shared_player=False,
                shared_confirmation=None, refuse_shared=False):
        """Queue a display; authorization for the target belongs to the caller.

        Confirmed presets may update a player already feeding other outputs,
        then route it to the target. Existing receivers see the new still too.
        """
        output = _port(output, "Output")
        if not isinstance(media_id, str) or not media_id.strip() or len(media_id) > 128:
            raise ValueError("Choose a saved image.")
        if allowed_inputs is not None and not isinstance(allowed_inputs, (list, tuple, set)):
            raise ValueError("Allowed inputs must be a list of port numbers")
        if not isinstance(allow_shared_player, bool):
            raise ValueError("Shared player access must be true or false")
        allowed = {_port(source, "Allowed input") for source in (allowed_inputs or [])}
        if not VIDEO_ROUTING_LOCK.acquire(blocking=False):
            raise BusyError("An image or route is being applied. Please wait for it to finish.")
        job_id = None
        try:
            cfg, destinations = _configuration(self._get_config())
            now = time.time()
            job = {"id": uuid.uuid4().hex, "mediaId": media_id, "output": output,
                   "player": None, "videohubInput": None,
                   "status": "queued", "message": _MESSAGES["queued"], "error": "",
                   "createdAt": now, "updatedAt": now}
            job_id = job["id"]
            with self._lock:
                self._jobs[job_id] = job
                self._active_id = job_id
                while len(self._jobs) > 32:
                    self._jobs.popitem(last=False)
                result = copy.deepcopy(job)
            deadline = time.monotonic() + self._job_timeout
            threading.Thread(target=self._run,
                             args=(job_id, cfg, destinations, allowed, deadline, on_complete, allow_shared_player,
                                   copy.deepcopy(shared_confirmation)), kwargs={'refuse_shared': refuse_shared},
                             name="tdeck-media-display", daemon=True).start()
            return result
        except Exception:
            with self._lock:
                if job_id:
                    self._jobs.pop(job_id, None)
                    self._active_id = None
            VIDEO_ROUTING_LOCK.release()
            raise

    def get_job(self, job_id):
        with self._lock:
            if not isinstance(job_id, str) or job_id not in self._jobs:
                raise KeyError(job_id)
            return copy.deepcopy(self._jobs[job_id])

    def display_batch(self, selections, *, before_routes, on_complete=None, planned_routes=None):
        """Image-only VideoHub use: one reservation, no shared-player mutation.

        Caller authorizes every immutable selection before queueing. Ordinary
        routes run first; images allocate against their verified result. Keep
        entries are never written. Failure stops without undo or replay.
        """
        selections = copy.deepcopy(selections)
        if not selections or len({s['output'] for s in selections}) != len(selections):
            raise ValueError('Choose distinct outputs for preset images.')
        if not VIDEO_ROUTING_LOCK.acquire(blocking=False):
            raise BusyError('An image or route is being applied. Please wait.')
        try:
            cfg, destinations = _configuration(self._get_config())
            identity = uuid.uuid4().hex
            now = time.time()
            job = {'id': identity, 'status': 'queued', 'message': 'Applying VideoHub preset.',
                   'imagesCompleted': 0, 'createdAt': now, 'updatedAt': now}
            with self._lock:
                self._jobs[identity] = job
                self._active_id = identity
                while len(self._jobs) > 32:
                    self._jobs.popitem(last=False)
            result = copy.deepcopy(job)
            threading.Thread(target=self._run_batch,
                             args=(identity, selections, cfg, destinations, before_routes, on_complete,
                                   copy.deepcopy(planned_routes)),
                             name='tdeck-videohub-images', daemon=True).start()
            return result
        except Exception:
            with self._lock:
                if self._active_id is not None:
                    self._jobs.pop(self._active_id, None)
                    self._active_id = None
            VIDEO_ROUTING_LOCK.release()
            raise

    def _run_batch(self, identity, selections, cfg, destinations, before_routes, callback, planned_routes=None):
        attempted = False
        try:
            if planned_routes is not None:
                # The reservation already excludes other TDeck writes. Validate
                # all image allocations against the projected numeric result
                # before issuing even the first numeric command.
                projected = _strict_state(self._read_videohub())
                for output, source in planned_routes:
                    if not 1 <= output <= projected['output_count'] or not 1 <= source <= projected['input_count']:
                        raise ValueError('A preset route is outside the device port counts.')
                    projected['routing'][output - 1] = source
                for selection in selections:
                    destination = self._choose(destinations, projected, selection['output'],
                        set(selection.get('allowed_inputs') or []), False,
                        lambda player: self._player_usage.last_used(cfg, player))
                    projected['routing'][selection['output'] - 1] = destination['videohub_input']
            attempted = True
            before_routes()
            initial = _strict_state(self._read_videohub())
            verified = []
            for selection in selections:
                child = uuid.uuid4().hex
                now = time.time()
                with self._lock:
                    self._jobs[child] = {'id': child, 'mediaId': selection['media_id'],
                        'output': _port(selection['output'], 'Output'), 'status': 'queued',
                        'createdAt': now, 'updatedAt': now, '_batchChild': True}
                self._run(child, cfg, destinations, set(selection.get('allowed_inputs') or []),
                          time.monotonic() + self._job_timeout, None, False, None, refuse_shared=True)
                with self._lock:
                    outcome = self._jobs.pop(child)
                if outcome['status'] != 'succeeded':
                    raise RuntimeError(outcome['message'])
                verified.append(outcome)
                with self._lock:
                    self._jobs[identity]['imagesCompleted'] += 1
            final = _strict_state(self._read_videohub())
            image_outputs = {s['output'] for s in selections}
            if (final['input_count'] != initial['input_count']
                    or final['output_count'] != initial['output_count']
                    or any(source != final['routing'][index - 1]
                           for index, source in enumerate(initial['routing'], 1) if index not in image_outputs)):
                raise RuntimeError('Another output changed before final readback; check kept and numeric outputs.')
            manager = self._get_media_manager()
            for outcome in verified:
                if final['routing'][outcome['output'] - 1] != outcome['videohubInput']:
                    raise RuntimeError('An earlier image output changed before final readback.')
                self._check_media_selection(manager,
                    {'generation': outcome['confirmedGeneration'], 'slot': outcome['confirmedSlot']},
                    {'player': outcome['player']})
            self._finish(identity, 'succeeded', callback)
        except Exception as error:
            with self._lock:
                self._jobs[identity]['partial'] = attempted
                self._jobs[identity]['code'] = 'partial_failure' if attempted else 'preflight_failed'
            message = ('Preset stopped; earlier outputs may have changed. ' if attempted else
                       'Preset rejected before route or image writes. ')
            self._finish(identity, 'failed', callback, error=message + str(error))

    def active_job(self):
        with self._lock:
            return copy.deepcopy(self._jobs.get(self._active_id))

    def snapshot(self):
        with self._lock:
            job = self._jobs.get(self._active_id)
            if job is None and self._jobs:
                job = next(reversed(self._jobs.values()))
            return {"job": copy.deepcopy(job)}

    def _update(self, job_id, status, **fields):
        with self._lock:
            job = self._jobs[job_id]
            job.update(status=status, message=_MESSAGES[status], updatedAt=time.time(), **fields)

    def _remaining(self, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Display job reached its deadline")
        return remaining

    def _read(self, deadline):
        self._remaining(deadline)
        result = _strict_state(self._read_videohub())
        self._remaining(deadline)
        return result

    @staticmethod
    def _choose(destinations, state, output, allowed, allow_shared_player=False, last_used=None):
        if output > state["output_count"]:
            raise _DisplayFailure("This output is unavailable. Return to Routing and choose another output.",
                                  "Requested output exceeds the device-reported output count")
        if any(item["videohub_input"] > state["input_count"] for item in destinations):
            raise _DisplayFailure("Image display needs attention in Config.",
                                  "Configured media input exceeds the device-reported input count")
        eligible = [item for item in destinations if not allowed or item["videohub_input"] in allowed]
        if last_used is not None:
            eligible.sort(key=lambda item: last_used(item["player"]))
        if not eligible:
            raise _DisplayFailure("No image source is available for your access. Ask an administrator for help.",
                                  "No configured media VideoHub input is allowed for this user")
        current = state["routing"][output - 1]
        used_elsewhere = {source for index, source in enumerate(state["routing"], 1) if index != output}
        existing = next((item for item in eligible if item["videohub_input"] == current), None)
        if existing and current not in used_elsewhere:
            return existing
        # A shared current feed must be left alone: choose an alternative.
        alternatives = [item for item in eligible if item["videohub_input"] != current]
        free = [item for item in alternatives if item["videohub_input"] not in used_elsewhere]
        if free:
            return free[0]
        if allow_shared_player and alternatives:
            return alternatives[0]
        if not free:
            raise _DisplayFailure("All image players are in use on other outputs. Ask an administrator for help.",
                                  "Every allowed media input is currently routed to another output")
        return free[0]

    @staticmethod
    def _other_outputs(state, source, output):
        return {index for index, value in enumerate(state["routing"], 1) if index != output and value == source}

    def _check_unchanged(self, cfg, initial, current, destination, output):
        now, _ = _configuration(self._get_config())
        keys = ("atem_ip", "atem_host", "atem_port", "atem_media_enabled", "atem_media_node_path",
                "atem_media_destinations", "videohub_ip", "videohub_host", "videohub_port")
        source = destination["videohub_input"]
        changed = (any(cfg.get(key) != now.get(key) for key in keys)
                   or initial["input_count"] != current["input_count"]
                   or initial["output_count"] != current["output_count"]
                   or initial["routing"][output - 1] != current["routing"][output - 1]
                   or self._other_outputs(current, source, output) != self._other_outputs(initial, source, output))
        if changed:
            raise _DisplayFailure("Routing changed while preparing your image. Check the output before trying again.",
                                  "Setup, the target route, or the allocated media input changed during display")

    def _wait_ready(self, manager, deadline):
        connection_deadline = min(deadline, time.monotonic() + 10)
        while True:
            self._remaining(deadline)
            state = manager.snapshot()
            if state.get("connected") and state.get("ready"):
                return
            if time.monotonic() >= connection_deadline:
                raise _DisplayFailure("Image display is unavailable. Ask an administrator to check the connection.",
                                      "ATEM did not provide ready media state within the connection deadline")
            time.sleep(min(.05, max(.001, connection_deadline - time.monotonic())))

    @staticmethod
    def _check_media_selection(manager, outcome, destination):
        state = manager.snapshot()
        player = next((item for item in state.get("players", [])
                       if item.get("player") == destination["player"]), {})
        if (not state.get("connected") or not state.get("ready")
                or outcome.get("generation") is None
                or state.get("generation") != outcome["generation"]
                or player.get("type") != "still" or not outcome.get("slot")
                or player.get("slot") != outcome["slot"]):
            raise _DisplayFailure("The image source changed. Check the output before trying again.",
                                  "ATEM connection or selected still changed after the media transfer")

    def _run(self, job_id, cfg, destinations, allowed, deadline, on_complete, allow_shared_player,
             shared_confirmation, *, refuse_shared=False):
        stage = "preparing"
        try:
            self._update(job_id, stage)
            job = self.get_job(job_id)
            output = job["output"]
            initial = self._read(deadline)
            destination = self._choose(destinations, initial, output, allowed, not refuse_shared,
                                       lambda player: self._player_usage.last_used(cfg, player))
            shared = sorted(self._other_outputs(initial, destination["videohub_input"], output))
            config_key = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()
            allocation = {"player": destination["player"], "videohubInput": destination["videohub_input"],
                          "sharedOutputs": shared, "configKey": config_key}
            self._update(job_id, stage, player=destination["player"],
                         videohubInput=destination["videohub_input"],
                         sharedOutputs=shared, allocation=allocation)
            if shared and not allow_shared_player and shared_confirmation != allocation:
                self._finish(job_id, "confirmation_required", on_complete)
                return
            manager = self._get_media_manager()
            self._wait_ready(manager, deadline)
            self._check_unchanged(cfg, initial, self._read(deadline), destination, output)
            stage = "loading"
            self._update(job_id, stage)
            completed = threading.Event()
            outcome = {}
            outcome_lock = threading.Lock()

            def media_completed(result):
                if not isinstance(result, dict) or result.get("status") not in _TERMINAL:
                    return
                with outcome_lock:
                    if completed.is_set():
                        return
                    outcome.update(copy.deepcopy(result))
                    completed.set()

            manager.load(job["mediaId"], destination["player"], on_complete=media_completed)
            try:
                if not completed.wait(self._remaining(deadline)):
                    raise TimeoutError("ATEM did not finish the display job before its deadline")
                self._remaining(deadline)
            except TimeoutError:
                # Closing fences late ATEM commands before releasing the
                # VideoHub reservation. The transport also has its own deadline.
                manager.close()
                raise
            if outcome.get("status") != "succeeded":
                raise _DisplayFailure("The image could not be loaded. Please try again or ask an administrator.",
                                      str(outcome.get("error") or "ATEM media was not confirmed"))
            self._check_media_selection(manager, outcome, destination)
            # A confirmed replacement is use even if the later route fails.
            self._player_usage.record(cfg, destination["player"])
            stage = "routing"
            self._update(job_id, stage, mediaName=outcome.get("mediaName", ""),
                         confirmedGeneration=outcome.get('generation'), confirmedSlot=outcome.get('slot'))
            current = self._read(deadline)
            self._check_unchanged(cfg, initial, current, destination, output)
            self._check_media_selection(manager, outcome, destination)
            self._remaining(deadline)
            # An unchanged route says nothing about which still is selected.
            # Always load/verify the requested image above; only skip the
            # VideoHub write when this output already receives that player.
            if current["routing"][output - 1] != destination["videohub_input"]:
                self._route_videohub(output, destination["videohub_input"])
            final = self._read(deadline)
            if (final["output_count"] != initial["output_count"]
                    or final["input_count"] != initial["input_count"]
                    or final["routing"][output - 1] != destination["videohub_input"]
                    or self._other_outputs(final, destination["videohub_input"], output)
                    != self._other_outputs(initial, destination["videohub_input"], output)):
                raise _DisplayFailure("The TV did not confirm the image. Check the output before trying again.",
                                      "VideoHub final route readback did not confirm the target route and unchanged other receivers")
            self._check_media_selection(manager, outcome, destination)
            self._finish(job_id, "succeeded", on_complete)
        except Exception as error:
            if isinstance(error, _DisplayFailure):
                message = error.public_message
            elif isinstance(error, TimeoutError):
                message = "Displaying the image took too long. Check the output before trying again."
            elif stage == "routing":
                message = "The TV could not confirm the image. Check the output before trying again."
            elif stage == "loading":
                message = "The image could not be loaded. Please try again or ask an administrator."
            else:
                message = "Image display is unavailable. Ask an administrator to check Media setup."
            self._finish(job_id, "failed", on_complete, error=message, internal_error=str(error))

    def _finish(self, job_id, status, callback, *, error="", internal_error=""):
        with self._lock:
            job = self._jobs[job_id]
            if job["status"] in _TERMINAL:
                return
            job.update(status=status, message=error or _MESSAGES[status], error=error,
                       internalError=internal_error[:1000], updatedAt=time.time())
            if not job.get('_batchChild'):
                self._active_id = None
            result = copy.deepcopy(job)
        if not result.get('_batchChild'):
            VIDEO_ROUTING_LOCK.release()
        if callback:
            try:
                callback(result)
            except Exception:
                pass  # A logging failure must not change confirmed hardware state.

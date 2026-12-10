"""Per-night ordering, gaps, duplicates and idempotency. Owner: Member 1.

Problem Statement §6 and §8.4. One Night per session_id. Events are processed strictly in seq order;
early arrivals are parked; a missing seq is given up after config.gap_timeout_ms; a given-up seq that
arrives later gets 409 STALE_SEQ; a duplicate gets the stored response verbatim (or 409 PAYLOAD_MISMATCH).
"""
import asyncio
import copy
import logging
import time

from app import diag
from app._compat import compile_ruleset
from app.factnames import repair
from app.pipeline import apply
from app.session import Session

log = logging.getLogger("nightwatch.sequencer")
COMPILE_TIMEOUT_S = 6.5
SESSION_TTL_S = 3600


def _payload(ev):
    """Payload identity for duplicate detection (received_at is transport metadata, not the event)."""
    return {k: v for k, v in ev.items() if k != "received_at"}


class Night:
    def __init__(self, session: Session, gap_ms: int):
        self.session = session
        self.gap_s = max(gap_ms, 0) / 1000.0
        self.lock = asyncio.Lock()
        self.next_seq = 1
        self.parked: dict = {}        # seq -> (event, future)
        self.stored: dict = {}        # seq -> (payload, status, body)
        self.given_up: set = set()
        self.compile_tasks: dict = {}  # seq -> asyncio.Task
        self.timer = None
        self.timer_for = None
        self.last_seen = time.time()


nights: dict = {}      # session_id -> Night
sessions: dict = {}    # session_id -> Session (what validate() needs)


def _start_compile(night: Night, ev: dict):
    rules = ev["config"]["rules"] if ev["type"] == "SESSION_START" else ev["rules"]
    if ev["seq"] not in night.compile_tasks:
        night.compile_tasks[ev["seq"]] = asyncio.ensure_future(_compile_and_repair(rules))


async def _compile_and_repair(rules):
    compiled = await asyncio.wait_for(compile_ruleset(rules), timeout=COMPILE_TIMEOUT_S)
    return repair(copy.deepcopy(compiled))   # deep copy: never mutate the compiler's cache


def _reply(stored):
    _, status, body = stored
    return status, copy.deepcopy(body)


async def handle(ev: dict):
    """Returns (status, body) for one VALID event."""
    sid, seq = ev["session_id"], ev["seq"]
    if ev["type"] == "SESSION_START" and sid not in nights:
        session = Session(sid, ev["config"])
        night = Night(session, ev["config"]["gap_timeout_ms"])
        nights[sid], sessions[sid] = night, session
        _gc()
    night = nights[sid]
    night.last_seen = time.time()
    async with night.lock:
        if seq in night.stored:
            stored = night.stored[seq]
            if stored[0] != _payload(ev):
                return 409, {"error": "PAYLOAD_MISMATCH"}
            return _reply(stored)
        if seq in night.parked:
            pev, fut = night.parked[seq]
            if _payload(pev) != _payload(ev):
                return 409, {"error": "PAYLOAD_MISMATCH"}
        elif seq in night.given_up or seq < night.next_seq:
            return 409, {"error": "STALE_SEQ"}
        else:
            fut = asyncio.get_running_loop().create_future()
            night.parked[seq] = (ev, fut)
            if ev["type"] in ("SESSION_START", "RULES_UPDATE"):
                _start_compile(night, ev)          # eager: compile while earlier seqs are still missing
            if seq == night.next_seq:
                await _drain(night)
            else:
                _ensure_timer(night)
    return copy.deepcopy(await fut)


async def _drain(night: Night):
    """Process consecutive parked events. Caller holds night.lock."""
    while night.next_seq in night.parked:
        seq = night.next_seq
        ev, fut = night.parked.pop(seq)
        try:
            status, body = await apply(night.session, ev, night.compile_tasks.pop(seq, None))
        except Exception as e:  # noqa: BLE001 - never let one event kill the night
            log.exception("apply crashed seq=%s", seq)
            diag.record("pipeline", "crash", f"seq={seq} {type(e).__name__}: {e}")
            status, body = 200, {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
        night.stored[seq] = (_payload(ev), status, body)
        night.next_seq = seq + 1
        if not fut.done():
            fut.set_result((status, body))
    if night.parked:
        _ensure_timer(night)
    elif night.timer is not None:
        night.timer.cancel()
        night.timer, night.timer_for = None, None


def _ensure_timer(night: Night):
    """Start the gap timer for the currently missing seq (once per missing seq)."""
    if night.timer is not None and night.timer_for == night.next_seq and not night.timer.done():
        return
    if night.timer is not None and not night.timer.done():
        night.timer.cancel()
    night.timer_for = night.next_seq
    night.timer = asyncio.ensure_future(_gap_expired(night, night.next_seq))


async def _gap_expired(night: Night, missing: int):
    try:
        await asyncio.sleep(night.gap_s)
    except asyncio.CancelledError:
        return
    async with night.lock:
        if night.next_seq != missing or missing in night.parked or not night.parked:
            return
        night.given_up.add(missing)
        night.next_seq = missing + 1
        night.timer, night.timer_for = None, None
        diag.record("gap", "gave_up", f"{night.session.session_id} seq={missing}")
        await _drain(night)


def _gc():
    now = time.time()
    for sid in [s for s, n in nights.items() if now - n.last_seen > SESSION_TTL_S and not n.parked]:
        nights.pop(sid, None)
        sessions.pop(sid, None)

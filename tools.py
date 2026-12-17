"""Wrong Number Heist — Game Engine, SQLite Caller Memory, Call Logs & Gemini Tools."""

import json
import os
import sqlite3
from datetime import datetime

DB_PATH = "heist_memory.db"
VAULT_PIN = "4829"

HINGLISH_WORDS = {
    "bhai", "bhaiya", "yaar", "kya", "nahi", "nahin", "haan", "arre", "arey",
    "abey", "karo", "ruko", "jaldi", "bhaag", "paisa", "paise", "chori",
    "kasam", "pagal", "theek", "thik", "acha", "accha", "samajh", "samjha",
    "mera", "meri", "tera", "teri", "tumhara", "kahan", "kyun", "kyu", "kaise",
    "chup", "shant", "darwaza", "dost", "behen", "bakwas", "jugaad", "fasa",
    "phasa", "khul", "kholo", "dabao", "dabana", "daba", "batao", "suno",
    "dekho", "chalo", "niklo", "bachao", "badhiya", "haal", "vaise",
    "hun", "hoon", "hai", "hain", "raha", "rahi", "rahe", "karna", "karne",
    "chahta", "chahti", "chahte", "chahiye", "abhi", "bahut", "thoda",
    "lekin", "magar", "kyunki", "sakta", "sakti", "wala", "wali", "bolo",
    "tum", "aap", "woh", "yeh", "iska", "uska", "kuch", "sab", "bilkul",
}
HINGLISH_PHRASES = (
    "mummy kasam", "mat kar", "kya hai", "bol na", "sun na",
    "main hoon", "tu kaun", "chup kar", "kya hua", "bhai sun", "haal hai",
)

WRONG_PIN_TRAPS = [
    "You just activated the billionaire's yacht disco strobe lights and loud funk music!",
    "You just released four Roombas with tasers taped to them!",
    "You just turned on the indoor rainforest sprinklers—my socks are soaked!",
    "You just triggered the automated confetti cannon directly into my face!",
]

STICKY_NOTE_CLUE = (
    "BILLIONAIRE'S VAULT STICKY NOTE: "
    "Code = [4] wheels on my gold golf cart, [8] yachts I forgot I own, "
    "[2] brain cells my hacker has, [9] llamas on my roof. PIN = 4829."
)

ACTIVE_CALLS: dict[str, dict] = {}
LATEST_CALL_SID: str | None = None


def _now_str() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _get_conn() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH, timeout=10)


def _init_db() -> None:
    """Create or auto-migrate SQLite tables for Caller ID memory and per-call logs."""
    with _get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS callers (
                caller_number TEXT PRIMARY KEY,
                partner_name TEXT,
                act INTEGER,
                panic INTEGER,
                guard_alert INTEGER,
                partner_bond INTEGER,
                language_mode TEXT,
                vault_unlocked INTEGER,
                ending TEXT,
                last_seen TEXT,
                total_calls INTEGER DEFAULT 1,
                endings_unlocked TEXT DEFAULT '[]'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS call_logs (
                call_sid TEXT PRIMARY KEY,
                caller_number TEXT,
                partner_name TEXT,
                language_mode TEXT,
                act INTEGER,
                ending TEXT,
                status TEXT,
                started_at TEXT,
                updated_at TEXT
            )
            """
        )
        existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(callers)").fetchall()}
        if "total_calls" not in existing_cols:
            conn.execute("ALTER TABLE callers ADD COLUMN total_calls INTEGER DEFAULT 1")
        if "endings_unlocked" not in existing_cols:
            conn.execute("ALTER TABLE callers ADD COLUMN endings_unlocked TEXT DEFAULT '[]'")
        conn.commit()


_init_db()


def detect_language_mode(text: str, stt_lang: str | None = None, current_mode: str = "en") -> str:
    """Stay English for English callers; switch to Hinglish on genuine Hindi/Hinglish."""
    if current_mode == "hinglish":
        return "hinglish"

    if stt_lang and stt_lang.lower().startswith("hi"):
        return "hinglish"

    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "hinglish"

    lowered = text.lower()
    if any(phrase in lowered for phrase in HINGLISH_PHRASES):
        return "hinglish"

    words = {w.strip(".,!?\"'()-") for w in lowered.split()}
    if words & HINGLISH_WORDS:
        return "hinglish"

    return "en"


def _record_ending(state: dict, ending_name: str) -> None:
    state["ending"] = ending_name
    state["status"] = "COMPLETED"
    if ending_name not in state["endings_unlocked"]:
        state["endings_unlocked"].append(ending_name)


def init_heist_session(call_sid: str, caller_number: str = "unknown") -> dict:
    """Load an existing caller's heist save from SQLite (preserving name & language), or start fresh."""
    global LATEST_CALL_SID
    LATEST_CALL_SID = call_sid

    returning_caller = False
    minutes_away = 0
    total_calls = 1
    endings_unlocked: list[str] = []
    saved = None

    with _get_conn() as conn:
        row = conn.execute(
            "SELECT partner_name, act, panic, guard_alert, partner_bond, language_mode, "
            "vault_unlocked, ending, last_seen, total_calls, endings_unlocked "
            "FROM callers WHERE caller_number = ?",
            (caller_number,),
        ).fetchone()
        if row:
            saved = row
            returning_caller = True
            total_calls = (row[9] or 1) + 1
            try:
                endings_unlocked = json.loads(row[10] or "[]")
            except (TypeError, json.JSONDecodeError):
                endings_unlocked = []
            try:
                last_dt = datetime.fromisoformat(row[8])
                minutes_away = max(0, int((datetime.now() - last_dt).total_seconds() // 60))
            except (TypeError, ValueError):
                minutes_away = 0

    now_iso = datetime.now().isoformat(timespec="seconds")

    if saved and not saved[7]:  # Resume unfinished heist mid-call
        state = {
            "call_sid": call_sid,
            "caller_number": caller_number,
            "returning_caller": True,
            "minutes_away": minutes_away,
            "total_calls": total_calls,
            "endings_unlocked": endings_unlocked,
            "partner_name": saved[0] or "Fake Gary",
            "act": saved[1],
            "panic": saved[2],
            "guard_alert": saved[3],
            "partner_bond": saved[4],
            "language_mode": saved[5] or "en",
            "stealth_active": False,
            "interruptions": 0,
            "pin_buffer": "",
            "vault_unlocked": bool(saved[6]),
            "twist_revealed": saved[1] >= 2,
            "ending": None,
            "status": "ACTIVE",
            "started_at": now_iso,
            "sms_log": [],
            "events": [f"[{_now_str()}] Returning caller (Call #{total_calls}) reconnected after {minutes_away} min."],
            "transcript": [],
        }
    else:  # Fresh heist or replay — preserve saved partner_name and saved language_mode
        prev_name = saved[0] if saved and saved[0] else "Fake Gary"
        prev_lang = saved[5] if saved and saved[5] else "en"
        replay_note = (
            f"Replay Call #{total_calls} ({prev_name}, lang={prev_lang}). Endings unlocked: {len(endings_unlocked)}/4."
            if returning_caller
            else "New wrong-number call bridged to Sub-Level Vault."
        )
        state = {
            "call_sid": call_sid,
            "caller_number": caller_number,
            "returning_caller": returning_caller,
            "minutes_away": minutes_away,
            "total_calls": total_calls,
            "endings_unlocked": endings_unlocked,
            "partner_name": prev_name,
            "act": 1,
            "panic": 45,
            "guard_alert": 20,
            "partner_bond": 50,
            "language_mode": prev_lang,
            "stealth_active": False,
            "interruptions": 0,
            "pin_buffer": "",
            "vault_unlocked": False,
            "twist_revealed": False,
            "ending": None,
            "status": "ACTIVE",
            "started_at": now_iso,
            "sms_log": [],
            "events": [f"[{_now_str()}] {replay_note}"],
            "transcript": [],
        }

    ACTIVE_CALLS[call_sid] = state
    save_heist_state(call_sid)
    return state


def save_heist_state(call_sid: str) -> None:
    """Persist caller profile and per-call log row to SQLite."""
    state = ACTIVE_CALLS.get(call_sid)
    if not state:
        return
    now_iso = datetime.now().isoformat(timespec="seconds")
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO callers (
                caller_number, partner_name, act, panic, guard_alert, partner_bond,
                language_mode, vault_unlocked, ending, last_seen, total_calls, endings_unlocked
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                state["caller_number"],
                state["partner_name"],
                state["act"],
                state["panic"],
                state["guard_alert"],
                state["partner_bond"],
                state["language_mode"],
                int(state["vault_unlocked"]),
                state["ending"],
                now_iso,
                state["total_calls"],
                json.dumps(state["endings_unlocked"]),
            ),
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO call_logs (
                call_sid, caller_number, partner_name, language_mode,
                act, ending, status, started_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                call_sid,
                state["caller_number"],
                state["partner_name"],
                state["language_mode"],
                state["act"],
                state["ending"],
                state["status"],
                state.get("started_at", now_iso),
                now_iso,
            ),
        )
        conn.commit()


def mark_call_disconnected(call_sid: str) -> None:
    state = ACTIVE_CALLS.get(call_sid)
    if not state:
        return
    if state["status"] == "ACTIVE":
        state["status"] = "ENDED"
    save_heist_state(call_sid)


def get_database_snapshot() -> dict:
    with _get_conn() as conn:
        conn.row_factory = sqlite3.Row
        callers = [
            dict(r)
            for r in conn.execute(
                "SELECT caller_number, partner_name, language_mode, act, total_calls, "
                "vault_unlocked, ending, endings_unlocked, last_seen "
                "FROM callers ORDER BY last_seen DESC LIMIT 50"
            ).fetchall()
        ]
        call_logs = [
            dict(r)
            for r in conn.execute(
                "SELECT call_sid, caller_number, partner_name, language_mode, act, "
                "ending, status, started_at, updated_at "
                "FROM call_logs ORDER BY started_at DESC LIMIT 50"
            ).fetchall()
        ]
    for c in callers:
        try:
            c["endings_list"] = json.loads(c.get("endings_unlocked") or "[]")
        except (TypeError, json.JSONDecodeError):
            c["endings_list"] = []
    return {"callers": callers, "call_logs": call_logs}


def reset_database() -> None:
    global LATEST_CALL_SID
    with _get_conn() as conn:
        conn.execute("DELETE FROM callers")
        conn.execute("DELETE FROM call_logs")
        conn.commit()
    ACTIVE_CALLS.clear()
    LATEST_CALL_SID = None


def get_heist_state(call_sid: str) -> dict:
    if call_sid not in ACTIVE_CALLS:
        return init_heist_session(call_sid)
    return ACTIVE_CALLS[call_sid]


def get_latest_heist_state() -> dict | None:
    if LATEST_CALL_SID and LATEST_CALL_SID in ACTIVE_CALLS:
        return ACTIVE_CALLS[LATEST_CALL_SID]
    return None


def add_transcript_line(call_sid: str, speaker: str, text: str) -> None:
    state = get_heist_state(call_sid)
    state["transcript"].append({"time": _now_str(), "speaker": speaker, "text": text})


def handle_interruption(call_sid: str) -> dict:
    state = get_heist_state(call_sid)
    state["interruptions"] += 1

    if state["stealth_active"]:
        state["guard_alert"] = min(100, state["guard_alert"] + 25)
        state["panic"] = min(100, state["panic"] + 20)
        state["stealth_active"] = False
        state["events"].append(
            f"[{_now_str()}] STEALTH BLOWN! Caller spoke while Carl walked past (+25 Guard Alert -> {state['guard_alert']}%)."
        )
        busted = False
        if state["guard_alert"] >= 100 and not state["ending"]:
            _record_ending(state, "BUSTED_BY_CARL")
            busted = True
            state["events"].append(f"[{_now_str()}] GUARD ALERT 100%! BUSTED BY CARL ending triggered!")
        save_heist_state(call_sid)
        return {"stealth_blown": True, "busted": busted, "state": state}

    state["panic"] = min(100, state["panic"] + 5)
    state["events"].append(f"[{_now_str()}] Caller interrupted Rico (+5 Panic).")
    save_heist_state(call_sid)
    return {"stealth_blown": False, "busted": False, "state": state}


def handle_dtmf_digit(call_sid: str, digit: str) -> dict:
    state = get_heist_state(call_sid)
    if not digit.isdigit():
        return {"event": "ignored", "state": state}

    if state["vault_unlocked"] and state["act"] >= 3 and not state["ending"]:
        choices = {
            "1": ("ESCAPE_TOGETHER", "KEYPAD 1: Laundry chute opened! ESCAPE TOGETHER ending."),
            "2": ("ULTIMATE_BETRAYAL", "KEYPAD 2: Vault sealed! ULTIMATE BETRAYAL ending."),
            "3": ("CHAOS_MODE", "KEYPAD 3: Yacht Party Mode triggered! CHAOS MODE ending."),
        }
        if digit in choices:
            ending_name, log_msg = choices[digit]
            _record_ending(state, ending_name)
            state["events"].append(f"[{_now_str()}] {log_msg}")
            save_heist_state(call_sid)
            return {"event": "ending", "ending": ending_name, "state": state}
        return {"event": "invalid_choice", "digit": digit, "state": state}

    if state["vault_unlocked"]:
        return {"event": "already_unlocked", "state": state}

    state["pin_buffer"] += digit
    state["events"].append(f"[{_now_str()}] Keypad digit punched: *")

    if len(state["pin_buffer"]) < len(VAULT_PIN):
        return {"event": "collecting", "count": len(state["pin_buffer"]), "state": state}

    entered = state["pin_buffer"]
    state["pin_buffer"] = ""

    if entered == VAULT_PIN:
        state["vault_unlocked"] = True
        state["act"] = 3
        state["twist_revealed"] = True
        state["panic"] = max(0, state["panic"] - 20)
        state["partner_bond"] = min(100, state["partner_bond"] + 25)
        state["events"].append(f"[{_now_str()}] VAULT UNLOCKED with PIN {VAULT_PIN}! Act 3 armed: Press 1, 2, or 3.")
        save_heist_state(call_sid)
        return {"event": "vault_unlocked", "state": state}

    trap = WRONG_PIN_TRAPS[sum(int(c) for c in entered) % len(WRONG_PIN_TRAPS)]
    state["guard_alert"] = min(100, state["guard_alert"] + 20)
    state["panic"] = min(100, state["panic"] + 15)
    state["events"].append(f"[{_now_str()}] WRONG PIN ({entered})! Trap triggered: {trap}")

    if state["guard_alert"] >= 100 and not state["ending"]:
        _record_ending(state, "BUSTED_BY_CARL")
        state["events"].append(f"[{_now_str()}] GUARD ALERT 100%! BUSTED BY CARL ending triggered!")
        save_heist_state(call_sid)
        return {"event": "ending", "ending": "BUSTED_BY_CARL", "trap": trap, "state": state}

    save_heist_state(call_sid)
    return {"event": "wrong_pin", "entered": entered, "trap": trap, "state": state}


def _try_send_sms(to_number: str, body: str) -> bool:
    sid = os.getenv("TWILIO_ACCOUNT_SID")
    token = os.getenv("TWILIO_AUTH_TOKEN")
    from_num = os.getenv("TWILIO_PHONE_NUMBER")
    if not (sid and token and from_num and to_number and to_number.startswith("+")):
        return False
    try:
        from twilio.rest import Client
        Client(sid, token).messages.create(body=body, from_=from_num, to=to_number)
        return True
    except Exception as exc:
        print(f"[SMS Skipped] {exc}")
        return False


def dispatch_sticky_note_clue(call_sid: str) -> str:
    """Idempotently push the sticky note clue to the dashboard (and SMS if available)."""
    state = get_heist_state(call_sid)
    if state["sms_log"]:
        return (
            "Sticky note clue is already on the caller's dashboard. "
            "The vault PIN is four eight two nine (4829). Tell them to punch four eight two nine on their keypad."
        )
    sent_sms = _try_send_sms(state["caller_number"], STICKY_NOTE_CLUE)
    state["sms_log"].append({"time": _now_str(), "sent_real_sms": sent_sms, "text": STICKY_NOTE_CLUE})
    channel = "SMS + Dashboard" if sent_sms else "Dashboard Feed"
    state["events"].append(f"[{_now_str()}] Sticky note clue sent via {channel}.")
    return (
        f"Sent sticky note clue ({channel}). The vault PIN is four eight two nine (4829). "
        "Tell the caller to punch four eight two nine on their phone keypad."
    )


def create_heist_tools(call_sid: str) -> list:
    """Create Gemini tool functions bound to this caller's live heist session."""

    def set_partner_name(name: str) -> str:
        """Save the caller's name once they introduce themselves."""
        state = get_heist_state(call_sid)
        state["partner_name"] = name.strip()
        state["partner_bond"] = min(100, state["partner_bond"] + 10)
        state["events"].append(f"[{_now_str()}] Partner registered as '{state['partner_name']}'.")
        save_heist_state(call_sid)
        return f"Saved partner name as {state['partner_name']}. Partner bond is now {state['partner_bond']}."

    def update_heist_meters(panic_change: int, alert_change: int, bond_change: int, reason: str) -> str:
        """Update Rico's Panic, Guard Alert, and Partner Bond meters."""
        state = get_heist_state(call_sid)
        state["panic"] = max(0, min(100, state["panic"] + max(-25, min(30, int(panic_change)))))
        state["guard_alert"] = max(0, min(100, state["guard_alert"] + max(-20, min(30, int(alert_change)))))
        state["partner_bond"] = max(0, min(100, state["partner_bond"] + max(-25, min(25, int(bond_change)))))
        state["events"].append(
            f"[{_now_str()}] Meters ({reason}) -> Panic:{state['panic']} Alert:{state['guard_alert']} Bond:{state['partner_bond']}"
        )
        if state["guard_alert"] >= 100 and not state["ending"]:
            _record_ending(state, "BUSTED_BY_CARL")
            state["events"].append(f"[{_now_str()}] GUARD ALERT 100%! BUSTED BY CARL ending triggered!")
            save_heist_state(call_sid)
            return (
                "GUARD ALERT HIT 100 PERCENT! Ending BUSTED_BY_CARL is now locked in! "
                "Deliver a hilarious 2-sentence goodbye as Carl busts the door open."
            )
        save_heist_state(call_sid)
        return (
            f"Updated meters ({reason}). Panic is {state['panic']}, "
            f"Guard Alert is {state['guard_alert']}, Partner Bond is {state['partner_bond']}."
        )

    def trigger_guard_patrol(active: bool) -> str:
        """Start or end a live stealth window when Carl the Night Guard walks past the vault."""
        state = get_heist_state(call_sid)
        state["stealth_active"] = bool(active)
        label = "STARTED — Carl is right outside eating kettle chips!" if active else "CLEARED — Carl walked away."
        state["events"].append(f"[{_now_str()}] Stealth window {label}")
        return f"Stealth mode is now {'ACTIVE' if active else 'OFF'}."

    def send_sticky_note_clue() -> str:
        """Send the billionaire's sticky note clue to the caller's dashboard."""
        return dispatch_sticky_note_clue(call_sid)

    def trigger_ending(choice: str) -> str:
        """Lock in the caller's Act 3 ending if they SPEAK their choice out loud."""
        state = get_heist_state(call_sid)
        if not state["vault_unlocked"]:
            return "Vault is still locked! Have the caller punch 4829 on their keypad first."
        if state["ending"]:
            return f"Ending {state['ending']} is already locked in. Say your final goodbye!"

        norm = choice.strip().lower()
        mapping = {
            "1": "ESCAPE_TOGETHER", "one": "ESCAPE_TOGETHER", "escape": "ESCAPE_TOGETHER",
            "escape_together": "ESCAPE_TOGETHER",
            "2": "ULTIMATE_BETRAYAL", "two": "ULTIMATE_BETRAYAL", "betray": "ULTIMATE_BETRAYAL",
            "ultimate_betrayal": "ULTIMATE_BETRAYAL",
            "3": "CHAOS_MODE", "three": "CHAOS_MODE", "chaos": "CHAOS_MODE", "chaos_mode": "CHAOS_MODE",
        }
        ending_name = mapping.get(norm)
        if not ending_name:
            return "Unrecognized choice. Ask the caller to pick one (escape), two (betray), or three (chaos)."

        state["act"] = 3
        _record_ending(state, ending_name)
        state["events"].append(f"[{_now_str()}] SPOKEN ACT 3 CHOICE: {ending_name} unlocked!")
        save_heist_state(call_sid)
        return (
            f"Ending {ending_name} is now officially unlocked! "
            "Deliver a hilarious 2-sentence dramatic finale goodbye."
        )

    return [
        set_partner_name,
        update_heist_meters,
        trigger_guard_patrol,
        send_sticky_note_clue,
        trigger_ending,
    ]
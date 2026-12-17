"""Wrong Number Heist — Production FastAPI + Twilio ConversationRelay + Gemini Server."""

import asyncio
import html
import json
import os
import re
import sqlite3
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response
from google import genai
from google.genai import types

from tools import (
    DB_PATH,
    add_transcript_line,
    create_heist_tools,
    detect_language_mode,
    dispatch_sticky_note_clue,
    get_database_snapshot,
    get_heist_state,
    get_latest_heist_state,
    handle_dtmf_digit,
    handle_interruption,
    init_heist_session,
    mark_call_disconnected,
    reset_database,
    save_heist_state,
)

load_dotenv()

# --- Configuration ---
PORT = int(os.getenv("PORT", "8080"))
RAW_DOMAIN = (
    os.getenv("PUBLIC_DOMAIN")
    or os.getenv("RENDER_EXTERNAL_HOSTNAME")
    or "localhost:8080"
).strip()
DOMAIN = RAW_DOMAIN.replace("https://", "").replace("http://", "").strip("/")
WS_URL = f"wss://{DOMAIN}/ws"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
MOCK_MODE = os.getenv("MOCK_MODE", "false").strip().lower() == "true"
RICO_VOICE = os.getenv("RICO_VOICE", "c6SfcYrb2t09NHXiT80T-v4-0.35_0.8")

TTS_SANITIZE_RE = re.compile(r"[*_`#~]+|[\U00010000-\U0010ffff]")


STEALTH_CUE_RE = re.compile(
    r"(make a (single )?sound|don't breathe|hold your breath|"
    r"(stay|be|keep) (totally |completely )?(quiet|silent|still)|"
    r"not a (peep|word|whisper)|\bshh+\b|\bchup\b|आवाज़ मत|"
    r"carl.{0,25}(coming|walking|patrol|right outside|right below|right under|just stepped|approaching|footsteps|loafers)|"
    r"(kettle|vinegar|potato) chips?|chip patrol)",
    re.IGNORECASE,
)

DEFAULT_GREETING = (
    "[gasp] Gary?! Gary, why does your voice sound different—wait, you are NOT Gary, are you?! "
    "[fast] Oh no, no, no, do NOT hang up! I am wedged sideways in an air vent above a billionaire's vault, "
    "my actual hacker just quit over twelve dollars of garlic bread, and you sound like someone who owns a laptop. "
    "Please tell me your name and help me get past these lasers!"
)

SYSTEM_PROMPT = """You are RICO, a hilarious, loud, overconfident, catastrophically underprepared MALE amateur thief trapped inside a ridiculous tech billionaire's vault. You accidentally wrong-number dialed the caller after your real hacker (Gary) quit mid-heist over unpaid garlic bread.

VOICE ACTING & COMEDY DELIVERY (CRITICAL):
1. This is a LIVE PHONE CALL voiced by ElevenLabs v4. Keep replies PUNCHY: 2 short sentences max! Never monologue.
2. Use ElevenLabs v4 acting tags naturally: [whispering], [gasp], [laughs], [sighs], [fast], [slowly], [sarcastic].
3. Never use markdown, bullet points, emojis, or asterisks. Spell out numbers (say "four eight two nine" instead of 4829).
4. Commit to comedy: massive Ocean's Eleven ego colliding with zero real competence. Call the guard "Carl" (who eats loud chips on patrol).

STRICT IDENTITY & BILINGUAL RULES (OBEY EVERY TURN):
- Look at the hidden [SYSTEM STATE] block at the start of every message. NEVER read [SYSTEM STATE] aloud.
- If name_known is True: NEVER ask for the caller's name! Address them directly by their saved partner name.
- If language_mode is "en": Speak 100% in hilarious, sharp ENGLISH. Do NOT insert any Hindi words.
- If language_mode is "hinglish": Switch into hilarious HINGLISH (cool Hollywood heist ego colliding with frantic Desi panic). Write Hindi words in Devanagari script and English words in English, e.g.: "[gasp] अरे भाई, मम्मी कसम, the Roomba has a taser! जल्दी करो!"

3-ACT HEIST PACING & TOOLS:
- Act 1 (Air Vent & Stealth): If name_known is False, get the caller's name (call set_partner_name). Trigger ONE quick stealth scare with trigger_guard_patrol(True) when Carl walks past—whisper and warn them to stay quiet for five seconds. Once stealth clears, the sticky note clue (PIN four eight two nine) will appear on their dashboard—tell them to punch four eight two nine on their PHONE KEYPAD.
- Act 2 & 3 (Vault Open & Final Choice): Once vault_unlocked is True, reveal the twist: there is NO diamond—just a solid-gold rubber duck and a cringe two thousand nine boy-band audition tape! Tell them alarms are blaring and to press ONE on their keypad to escape together, TWO to betray you, or THREE for Yacht Party Chaos Mode.
- Only call tools when state genuinely changes (do not spam tool calls every turn).
"""

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
client = None
if not MOCK_MODE:
    if not GOOGLE_API_KEY:
        raise ValueError("GOOGLE_API_KEY not set in .env (or set MOCK_MODE=true for offline testing).")
    client = genai.Client(api_key=GOOGLE_API_KEY)

chat_sessions: dict[str, object] = {}

app = FastAPI(title="Wrong Number Heist — Twilio Voice NPC")


def sanitize_tts_token(text: str) -> str:
    return TTS_SANITIZE_RE.sub("", text).strip()


def detect_spoken_act3_digit(text: str) -> str | None:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower()).strip()
    words = set(cleaned.split())
    matches = []
    if words & {"1", "one", "ek", "escape", "chute", "laundry", "bhaag", "bhag"}:
        matches.append("1")
    if words & {"2", "two", "betray", "betrayal", "dhokha", "lock"}:
        matches.append("2")
    if words & {"3", "three", "teen", "chaos", "party", "yacht", "disco"}:
        matches.append("3")
    return matches[0] if len(matches) == 1 else None


def get_returning_greeting(caller_number: str) -> str:
    """Greet returning callers by name in their saved language—never re-ask their name."""
    if not caller_number or caller_number == "unknown":
        return DEFAULT_GREETING
    try:
        with sqlite3.connect(DB_PATH) as conn:
            row = conn.execute(
                "SELECT partner_name, act, language_mode, ending, last_seen, total_calls "
                "FROM callers WHERE caller_number = ?",
                (caller_number,),
            ).fetchone()
    except sqlite3.Error:
        return DEFAULT_GREETING

    if not row:
        return DEFAULT_GREETING

    name = row[0]
    lang = row[2] or "en"
    prev_ending = row[3]
    total_calls = (row[5] or 1) + 1

    if not name or name == "Fake Gary":
        return DEFAULT_GREETING

    if prev_ending:
        if lang == "hinglish":
            return (
                f"[gasp] {name}?! अरे भाई, तुम फिर से वापस आ गए—Call number {total_calls}! "
                "[fast] मैं फिर से इसी अरबपति के air vent में फँस गया हूँ और Carl चिप्स लेकर आ रहा है! "
                "जल्दी बोलो, तैयार हो या नहीं?!"
            )
        return (
            f"[gasp] {name}?! Wait—you actually came back for another heist, Call number {total_calls}?! "
            "[fast] I somehow got wedged in this billionaire's air vent again and Carl is already crunching kettle chips outside! "
            "You ready to crack this vault with me or what?!"
        )

    try:
        mins = max(1, int((datetime.now() - datetime.fromisoformat(row[4])).total_seconds() // 60))
    except (TypeError, ValueError):
        mins = 2

    if lang == "hinglish":
        return (
            f"[gasp] {name}?! अरे भाई, you actually called back?! "
            f"[fast] पूरे {mins} minutes तक मुझे लेज़र के बीच लटका के छोड़ दिया! "
            "Okay listen, Carl is still eating chips outside—are you ready to finish this heist or not?!"
        )
    return (
        f"[gasp] {name}?! You actually called back?! "
        f"[fast] Do you know how long {mins} minutes feels when you are doing the splits between two security lasers?! "
        "Okay, breathe, I forgive you—are you ready to get me out of here?!"
    )


def build_state_context(state: dict, extra_note: str = "") -> str:
    lang_rule = (
        "STRICT ENGLISH ONLY — zero Hindi words"
        if state["language_mode"] == "en"
        else "HINGLISH MODE ACTIVE — hilarious mix of Hindi (in Devanagari) + English"
    )
    name_known = bool(state.get("partner_name") and state["partner_name"] != "Fake Gary")
    sticky_sent = bool(state.get("sms_log"))
    parts = [
        "[SYSTEM STATE — DO NOT READ ALOUD]",
        f"act={state['act']} | partner={state['partner_name']} | name_known={name_known} | vault_unlocked={state['vault_unlocked']} | sticky_note_sent={sticky_sent}",
        f"panic={state['panic']}/100 | guard_alert={state['guard_alert']}/100 | bond={state['partner_bond']}/100",
        f"stealth_active={state['stealth_active']} | ending={state['ending']}",
        f"language_rule={lang_rule}",
    ]
    if name_known:
        parts.append(f"IDENTITY_RULE=You already know the caller is {state['partner_name']}. Do NOT ask for their name.")
    if extra_note:
        parts.append(f"IMMEDIATE_EVENT={extra_note}")
    return "\n".join(parts) + "\n"


def mock_rico_reply(state: dict, user_text: str, extra_note: str = "") -> str:
    hi = state["language_mode"] == "hinglish"

    if "ENDING:BUSTED_BY_CARL" in extra_note:
        return (
            "[gasp] ओह नो! Carl ने दरवाज़ा तोड़ दिया! उसके हाथ में चिप्स और हथकड़ी दोनों हैं—मम्मी को बोलना मैं हीरो था! बाय!"
            if hi
            else "[gasp] Oh no! Carl just kicked the vault door open with kettle chips in one hand and handcuffs in the other! Tell my mom I died a legend—gotta go!"
        )
    if "STEALTH_SURVIVED" in extra_note:
        return (
            "[sighs] [whispering] बच गए भाई! Carl चिप्स खाते हुए निकल गया! अब जल्दी से अपने कीपैड पर four eight two nine दबाओ!"
            if hi
            else "[sighs] [whispering] Phew! Carl walked right past eating kettle chips—you are a ninja! Now punch four eight two nine on your phone keypad!"
        )
    if "STEALTH_BLOWN" in extra_note:
        return (
            "[gasp] अरे भाई चुप! Nothing to see here, Carl! यह मेरा haunted Bluetooth speaker है!"
            if hi
            else "[gasp] Shh! Nothing to see here, Carl! That was just my... haunted Bluetooth speaker! Have a blessed shift!"
        )
    if "WRONG_PIN" in extra_note:
        return (
            f"[gasp] भाई कौन सा बटन दबा दिया?! {extra_note}"
            if hi
            else f"[gasp] Wait—what did you just press?! {extra_note}"
        )
    if "VAULT_UNLOCKED" in extra_note:
        return (
            "[laughs] खुल गया! Wait... अरे यह क्या है?! डायमंड कहाँ है?! यहाँ सिर्फ़ एक सोने की बत्तख है! "
            "[fast] अलार्म बज गया! कीपैड पर ONE दबाओ भागने के लिए, TWO धोखा देने के लिए, या THREE Chaos Mode!"
            if hi
            else "[laughs] We are in! Wait... [slowly] where is the diamond?! It is a solid gold rubber duck and a boy-band tape! "
            "[fast] Alarms are blaring! Press ONE on your keypad to escape, TWO to betray me, or THREE for Chaos Mode!"
        )
    if "ENDING:ESCAPE_TOGETHER" in extra_note:
        return (
            "[laughs] हाहा! Laundry chute खुल गया! तुम मेरे बेस्ट हैकर हो, आधी सोने की बत्तख तुम्हारी—सीधा गोवा मिलते हैं!"
            if hi
            else "[laughs] Boom! Laundry chute is open! You are officially my ride-or-die hacker, half the golden duck is yours—bye!"
        )
    if "ENDING:ULTIMATE_BETRAYAL" in extra_note:
        return (
            "[gasp] तुमने मुझे अंदर बंद कर दिया?! Carl मेरे सामने चिप्स खा रहा है! मैं पुलिस को तुम्हारा नंबर दे रहा हूँ—बाय!"
            if hi
            else "[gasp] You locked me in?! Carl is literally staring at me eating kettle chips! I am giving the cops your number—goodbye!"
        )
    if "ENDING:CHAOS_MODE" in extra_note:
        return (
            "[laughs] भाई disco lights और sprinklers दोनों चालू हो गए! Carl नाच रहा है, मैं moonwalk करके निकल रहा हूँ—बाय!"
            if hi
            else "[laughs] Disco lights and sprinklers?! Carl is totally confused, I am moonwalking straight out the front door—peace out!"
        )

    if hi:
        return (
            "[fast] अरे भाई, listen carefully! मैं अभी वेंट में फँसा हूँ—वॉल्ट खोलने के लिए अपने कीपैड पर "
            "four eight two nine दबाओ, जल्दी!"
        )
    return (
        "[fast] Okay, awesome, I am trusting you with my entire life right now! "
        "Punch four eight two nine on your phone keypad to crack this vault before Carl finishes his chips!"
    )


def estimate_speech_seconds(spoken_text: str, min_sec: float = 2.0, max_sec: float = 7.5) -> float:
    spoken_only = re.sub(r"\[[^\]]+\]", "", spoken_text)
    words = len(spoken_only.split())
    return min(max_sec, max(min_sec, words * 0.36))


async def end_call_gracefully(websocket: WebSocket, call_sid: str, state: dict, spoken_text: str) -> None:
    is_simulator = call_sid.startswith("CA_SIM_")
    if is_simulator or MOCK_MODE:
        await asyncio.sleep(0.35)
    else:
        await asyncio.sleep(estimate_speech_seconds(spoken_text, min_sec=4.0, max_sec=9.5))

    handoff = json.dumps({
        "ending": state["ending"],
        "partner": state["partner_name"],
        "endings_unlocked": len(state["endings_unlocked"]),
    })
    try:
        await websocket.send_text(json.dumps({"type": "end", "handoffData": handoff}))
        print(f"[END CALL] Sent ConversationRelay end frame for {call_sid} | Ending={state['ending']}")
    except Exception as exc:
        print(f"[END CALL SKIPPED] {exc}")


async def stream_rico_response(
    websocket: WebSocket,
    call_sid: str,
    user_text: str,
    extra_note: str = "",
) -> str:
    """Generate a complete, tool-safe Gemini reply with retry so mid-sentence glitches never happen."""
    state = get_heist_state(call_sid)

    if MOCK_MODE:
        reply = sanitize_tts_token(mock_rico_reply(state, user_text, extra_note))
        await websocket.send_text(json.dumps({"type": "text", "token": reply, "last": True}))
        add_transcript_line(call_sid, "Rico", reply)
        return reply

    chat = chat_sessions.get(call_sid)
    if not chat:
        return ""

    prompt_payload = build_state_context(state, extra_note) + f"Caller said: {user_text}"

    def _call_gemini_once(msg: str) -> str:
        resp = chat.send_message(msg)
        text = (getattr(resp, "text", None) or "").strip()
        if not text:
            nudge = chat.send_message("Now speak your 2-sentence reply out loud to the caller.")
            text = (getattr(nudge, "text", None) or "").strip()
        return text

    clean_reply = ""
    last_err = None
    for attempt in range(2):
        try:
            raw_reply = await asyncio.to_thread(_call_gemini_once, prompt_payload)
            clean_reply = sanitize_tts_token(raw_reply)
            if clean_reply:
                break
        except Exception as exc:
            last_err = exc
            print(f"[Gemini Error attempt {attempt + 1}] {exc}")
            traceback.print_exc()
            if attempt == 0:
                await asyncio.sleep(0.4)

    if not clean_reply:
        err_name = type(last_err).__name__ if last_err else "EmptyReply"
        now_str = datetime.now().strftime("%H:%M:%S")
        state["events"].append(f"[{now_str}] Gemini fallback triggered ({err_name}) — used safe in-character backup.")
        clean_reply = sanitize_tts_token(mock_rico_reply(state, user_text, extra_note))

    await websocket.send_text(json.dumps({"type": "text", "token": clean_reply, "last": True}))
    add_transcript_line(call_sid, "Rico", clean_reply)
    print(f"[Rico -> {call_sid}] {clean_reply}")
    return clean_reply


@app.post("/twiml")
async def twiml_endpoint(request: Request):
    raw_body = (await request.body()).decode("utf-8", errors="ignore")
    form_data = parse_qs(raw_body)
    direction = form_data.get("Direction", ["inbound"])[0]
    caller_number = (
        form_data.get("To", ["unknown"])[0]
        if direction.startswith("outbound")
        else form_data.get("From", ["unknown"])[0]
    )

    greeting = html.escape(get_returning_greeting(caller_number), quote=True)

    xml_response = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <ConversationRelay
      url="{WS_URL}"
      welcomeGreeting="{greeting}"
      welcomeGreetingInterruptible="speech"
      ttsProvider="ElevenLabs"
      ttsLanguage="multi"
      voice="{RICO_VOICE}"
      elevenlabsTextNormalization="on"
      transcriptionProvider="Deepgram"
      speechModel="nova-3-general"
      transcriptionLanguage="multi"
      dtmfDetection="true"
      interruptible="any"
      interruptSensitivity="medium"
      echoPromptFiltering="true"
    />
  </Connect>
</Response>"""
    return Response(content=xml_response, media_type="text/xml")


@app.get("/api/state")
async def api_state():
    state = get_latest_heist_state()
    if not state:
        return JSONResponse({"active": False, "mock_mode": MOCK_MODE, "message": "Waiting for incoming call..."})
    return JSONResponse({"active": True, "mock_mode": MOCK_MODE, "state": state})


@app.get("/api/db")
async def api_db():
    return JSONResponse(get_database_snapshot())


@app.post("/api/db/reset")
async def api_db_reset():
    reset_database()
    return JSONResponse({"ok": True})


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page():
    dash_file = Path(__file__).parent / "dashboard.html"
    if dash_file.exists():
        return HTMLResponse(dash_file.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>Dashboard missing: create dashboard.html</h1>")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    call_sid: str | None = None
    end_sent = False
    first_turn = True
    opening_greeting = ""
    session_lock = asyncio.Lock()
    stealth_timer_task: asyncio.Task | None = None

    def cancel_stealth_timer() -> None:
        nonlocal stealth_timer_task
        if stealth_timer_task and not stealth_timer_task.done():
            stealth_timer_task.cancel()
        stealth_timer_task = None

    async def maybe_finish_call(spoken_text: str) -> None:
        nonlocal end_sent
        if end_sent or not call_sid:
            return
        st = get_heist_state(call_sid)
        if st.get("ending"):
            end_sent = True
            cancel_stealth_timer()
            await end_call_gracefully(websocket, call_sid, st, spoken_text)

    def schedule_stealth_auto_clear(warning_reply: str) -> None:
        """Guarantee Rico speaks again ~5s after warning the caller to stay quiet."""
        nonlocal stealth_timer_task
        if not call_sid:
            return
        cancel_stealth_timer()

        is_sim = call_sid.startswith("CA_SIM_")
        delay = 4.0 if is_sim else (estimate_speech_seconds(warning_reply, min_sec=2.0, max_sec=6.0) + 4.5)
        active_sid = call_sid

        async def _wait_and_clear() -> None:
            try:
                await asyncio.sleep(delay)
                async with session_lock:
                    if end_sent:
                        return
                    st = get_heist_state(active_sid)
                    if not st.get("stealth_active"):
                        return
                    st["stealth_active"] = False
                    st["partner_bond"] = min(100, st["partner_bond"] + 15)
                    st["panic"] = max(0, st["panic"] - 10)
                    now_str = datetime.now().strftime("%H:%M:%S")
                    st["events"].append(
                        f"[{now_str}] STEALTH SURVIVED! Caller stayed quiet until Carl passed (+15 Bond)."
                    )
                    # Push the sticky note directly in Python so it always appears with zero extra LLM round-trip
                    dispatch_sticky_note_clue(active_sid)
                    save_heist_state(active_sid)
                    print(f"[STEALTH CLEARED] {active_sid} — Sticky note dispatched, auto-resuming Rico!")

                    reply = await stream_rico_response(
                        websocket,
                        active_sid,
                        "(stayed completely silent until Carl walked past!)",
                        "STEALTH_SURVIVED! Carl walked away! The sticky note clue (PIN four eight two nine) is ALREADY on the caller's dashboard—do NOT call send_sticky_note_clue. Whisper 'Phew!', praise the caller, and tell them to punch four eight two nine on their phone keypad!",
                    )
                    await maybe_finish_call(reply)
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                print(f"[STEALTH TIMER ERROR] {exc}")

        stealth_timer_task = asyncio.create_task(_wait_and_clear())

    try:
        while True:
            raw_data = await websocket.receive_text()
            message = json.loads(raw_data)
            msg_type = message.get("type")

            if msg_type == "setup":
                call_sid = message["callSid"]
                direction = message.get("direction", "inbound")
                caller_number = (
                    message.get("to", "unknown")
                    if direction.startswith("outbound")
                    else message.get("from", "unknown")
                )
                # Compute exact opening greeting BEFORE init increments total_calls
                opening_greeting = get_returning_greeting(caller_number)
                state = init_heist_session(call_sid, caller_number)
                add_transcript_line(call_sid, "Rico", opening_greeting)
                print(
                    f"[SETUP] Call={call_sid} | Caller={caller_number} | "
                    f"Partner={state['partner_name']} | Call #{state['total_calls']} | Lang={state['language_mode']}"
                )

                if not MOCK_MODE and client:
                    chat_sessions[call_sid] = client.chats.create(
                        model=GEMINI_MODEL,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            tools=create_heist_tools(call_sid),
                            temperature=0.85,
                            max_output_tokens=220,
                        ),
                    )

            elif msg_type == "prompt":
                if not call_sid or end_sent:
                    continue
                if message.get("last") is False:
                    continue

                user_prompt = (message.get("voicePrompt") or "").strip()
                if not user_prompt:
                    continue

                cancel_stealth_timer()

                async with session_lock:
                    state = get_heist_state(call_sid)
                    stt_lang = message.get("lang")
                    new_lang_mode = detect_language_mode(user_prompt, stt_lang, state["language_mode"])
                    if new_lang_mode != state["language_mode"]:
                        state["language_mode"] = new_lang_mode
                        state["events"].append("[LANG SWITCH] Hinglish comedy mode activated and saved!")
                        save_heist_state(call_sid)

                    add_transcript_line(call_sid, state["partner_name"], user_prompt)
                    print(f"[CALLER ({state['language_mode']})] {user_prompt}")

                    extra_note = ""
                    if first_turn and opening_greeting:
                        extra_note = f"OPENING_GREETING_YOU_JUST_SPOKE={opening_greeting}"
                        first_turn = False

                    if state.get("vault_unlocked") and state.get("act", 1) >= 3 and not state.get("ending"):
                        spoken_digit = detect_spoken_act3_digit(user_prompt)
                        if spoken_digit:
                            end_res = handle_dtmf_digit(call_sid, spoken_digit)
                            if end_res.get("event") == "ending":
                                ending_name = end_res["ending"]
                                extra_note = (
                                    f"ENDING:{ending_name}! The caller locked in option {spoken_digit}! "
                                    "Deliver a hilarious 2-sentence dramatic goodbye right now—do NOT call any tools."
                                )

                    if state.get("stealth_active") and "ENDING:" not in extra_note:
                        res = handle_interruption(call_sid)
                        if res["busted"]:
                            extra_note = "ENDING:BUSTED_BY_CARL! The caller spoke during Carl's patrol and maxed out Guard Alert! Deliver a hilarious 2-sentence goodbye right now."
                        else:
                            extra_note = "STEALTH_BLOWN! The caller spoke out loud while Carl was right outside! Whisper a frantic cover-up to Carl right now!"

                    was_stealth = state.get("stealth_active", False)
                    reply = await stream_rico_response(websocket, call_sid, user_prompt, extra_note)
                    await maybe_finish_call(reply)

                    if not end_sent and not state.get("vault_unlocked") and not was_stealth:
                        if not state.get("stealth_active") and STEALTH_CUE_RE.search(reply):
                            state["stealth_active"] = True
                            now_str = datetime.now().strftime("%H:%M:%S")
                            state["events"].append(
                                f"[{now_str}] Stealth window auto-armed — stay quiet for ~5s while Carl passes."
                            )
                            save_heist_state(call_sid)

                        if state.get("stealth_active"):
                            schedule_stealth_auto_clear(reply)

            elif msg_type == "dtmf":
                if not call_sid or end_sent:
                    continue
                cancel_stealth_timer()

                async with session_lock:
                    digit = str(message.get("digit", ""))
                    result = handle_dtmf_digit(call_sid, digit)
                    event = result.get("event")
                    print(f"[DTMF] Digit={digit} -> Event={event}")

                    reply = ""
                    if event == "wrong_pin":
                        note = f"WRONG_PIN ({result['entered']})! {result['trap']} Do NOT call any tools—just react in 2 hilarious sentences!"
                        reply = await stream_rico_response(
                            websocket, call_sid, f"(punched wrong keypad PIN {result['entered']})", note
                        )
                    elif event == "vault_unlocked":
                        reply = await stream_rico_response(
                            websocket,
                            call_sid,
                            "(punched correct keypad PIN 4829 and unlocked the vault)",
                            "VAULT_UNLOCKED! Act 3 is ALREADY armed (do NOT call any tools). Reveal the absurd golden rubber duck + 2009 boy-band tape twist and tell them to press ONE (escape), TWO (betray), or THREE (Chaos Mode)!",
                        )
                    elif event == "ending":
                        ending_name = result["ending"]
                        reply = await stream_rico_response(
                            websocket,
                            call_sid,
                            f"(triggered ending via keypad: {ending_name})",
                            f"ENDING:{ending_name}! Deliver a hilarious 2-sentence dramatic goodbye right now—do NOT call any tools.",
                        )

                    if reply:
                        await maybe_finish_call(reply)

            elif msg_type == "interrupt":
                if not call_sid or end_sent:
                    continue
                cancel_stealth_timer()

                async with session_lock:
                    cut_at = message.get("utteranceUntilInterrupt", "")
                    res = handle_interruption(call_sid)
                    print(f"[INTERRUPT] Cut at='{cut_at}' | StealthBlown={res['stealth_blown']} | Busted={res['busted']}")
                    if res["busted"]:
                        reply = await stream_rico_response(
                            websocket,
                            call_sid,
                            "(blew cover during Carl's patrol and maxed out Guard Alert!)",
                            "ENDING:BUSTED_BY_CARL! Carl just kicked the vault door open! Deliver a hilarious 2-sentence goodbye right now.",
                        )
                        await maybe_finish_call(reply)
                    elif res["stealth_blown"]:
                        await stream_rico_response(
                            websocket,
                            call_sid,
                            "(spoke during Carl's stealth patrol!)",
                            "STEALTH_BLOWN! Carl the Night Guard heard the phone! Whisper a frantic cover-up right now!",
                        )

            elif msg_type == "error":
                print(f"[TWILIO ERROR] {message}")

    except WebSocketDisconnect:
        print(f"[DISCONNECT] Call {call_sid} ended.")
    finally:
        cancel_stealth_timer()
        if call_sid:
            mark_call_disconnected(call_sid)
            chat_sessions.pop(call_sid, None)


@app.get("/token")
async def get_voice_token(identity: str = Query(default="heist_player")):
    from twilio.jwt.access_token import AccessToken
    from twilio.jwt.access_token.grants import VoiceGrant
    from twilio.rest import Client

    account_sid = os.getenv("TWILIO_ACCOUNT_SID")
    auth_token = os.getenv("TWILIO_AUTH_TOKEN")
    api_key = os.getenv("TWILIO_API_KEY")
    api_secret = os.getenv("TWILIO_API_SECRET")
    app_sid = os.getenv("TWILIO_TWIML_APP_SID")

    if not all([account_sid, api_key, api_secret, app_sid]):
        return JSONResponse(
            {"error": "Missing TWILIO_API_KEY, TWILIO_API_SECRET, or TWILIO_TWIML_APP_SID in .env"},
            status_code=500,
        )

    safe_identity = re.sub(r"[^a-zA-Z0-9_-]", "", identity)[:32] or "heist_player"

    if auth_token and DOMAIN and DOMAIN != "localhost:8080":
        try:
            Client(account_sid, auth_token).applications(app_sid).update(
                voice_url=f"https://{DOMAIN}/twiml",
                voice_method="POST",
            )
        except Exception as e:
            print(f"[TOKEN] TwiML App sync warning: {e}")

    token = AccessToken(account_sid, api_key, api_secret, identity=safe_identity)
    token.add_grant(VoiceGrant(outgoing_application_sid=app_sid, incoming_allow=False))
    jwt_token = token.to_jwt()
    if isinstance(jwt_token, bytes):
        jwt_token = jwt_token.decode("utf-8")
    return JSONResponse({"token": jwt_token, "identity": safe_identity})


if __name__ == "__main__":
    mode_label = "OFFLINE MOCK MODE (0 Gemini API calls)" if MOCK_MODE else f"LIVE GEMINI ({GEMINI_MODEL})"
    print(f"Starting Wrong Number Heist on port {PORT} | {mode_label}")
    print(f"WebSocket URL: {WS_URL}")
    print(f"Live Dashboard: http://localhost:{PORT}/dashboard")
    uvicorn.run(app, host="0.0.0.0", port=PORT)
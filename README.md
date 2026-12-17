# Wrong Number Heist — Real-Time Voice AI Comedy Game

**Wrong Number Heist** is a live, voice-acted comedy heist game powered by **Twilio ConversationRelay**, **Google Gemini**, **ElevenLabs v4**, **Deepgram Nova-3**, and **FastAPI**.

Dial the live phone number—or call directly from your browser—and you accidentally intercept a frantic wrong-number call from **Rico**, an overconfident amateur thief wedged in an air vent above a billionaire's vault. Stay silent when Carl the Night Guard walks past, punch the vault PIN on your keypad, switch naturally between **English and Hinglish**, and unlock 4 different endings remembered across calls.

---

## Try It Live

Both entry points run the exact same Twilio + Gemini backend:

1. **Dial by Phone:** `+1 (762) 341-3467`
2. **Browser Dispatch Console:** `https://<YOUR-RENDER-APP>.onrender.com/dashboard`
   * Click **Call Rico** to connect via Twilio WebRTC using your mic and speakers.
   * Use the docked **DTMF Keypad** (`4-8-2-9` and `1` / `2` / `3`) while watching live meters, transcript, sticky-note clues, and the real-time SQLite database (`callers` & `call_logs`).
   * Click **+ New** next to *Caller Identity* to test a brand-new caller row live.

---

## Tech Stack (Plain-English Overview)

| Component | What It Does |
| :--- | :--- |
| **Twilio Programmable Voice** | Provides the live phone number (`+1 762-341-3467`) and routes both PSTN phone calls and browser WebRTC calls. |
| **Twilio ConversationRelay** | Real-time voice bridge handling Speech-to-Text, Text-to-Speech, barge-in interruptions, and keypad tones (DTMF) over a single WebSocket (`/ws`). |
| **Deepgram Nova-3** | Live multilingual speech transcription (English + Hindi/Hinglish). |
| **ElevenLabs v4** | Expressive voice synthesis supporting acting tags (`[whispering]`, `[gasp]`, `[laughs]`, `[fast]`). |
| **Google Gemini (`gemini-3.5-flash-lite`)** | Drives Rico's dialogue and calls Python game tools. |
| **FastAPI + Uvicorn** | Serves webhooks, browser tokens, the Dispatch Console UI, and the `/ws` real-time call loop. |
| **SQLite (`heist_memory.db`)** | Persists caller profiles (`callers`) and session history (`call_logs`) across calls. |
| **Twilio Voice JS SDK** | Powers the in-browser WebRTC dialer and DTMF keypad inside `dashboard.html`. |

---

## How It Works (End-to-End Call Flow)

Phone calls and browser calls only differ in how they reach Twilio; after that, they follow the exact same pipeline:

```text
  [Phone: +1 762-341-3467]             [Browser: dashboard.html]
             |                           1. GET /token -> Signed Twilio JWT
             |                           2. WebRTC Audio -> TwiML App
             +------------+--------------+
                          |
                          v
               [Twilio Voice Network]
                 |                ^
   3. POST /twiml|                | 4. TwiML: <ConversationRelay url="wss://.../ws">
                 v                |
        +-----------------------------------+
        |     FastAPI Server (main.py)      |
        +-----------------------------------+
          |       ^          |           ^
   5. WS  |       | 8. Reply | 6. State  | 7. AI Reply
   Events |       |    Text  |    & Tools|    + Tools
          v       |          v           |
     [ConversationRelay]  [tools.py]  [Gemini 3.5]
     (Deepgram +          (& SQLite)  (Flash-Lite)
      ElevenLabs v4)

## Setup & Deployment

### Local Development & Testing (with ngrok)
During early development and live voice testing, **ngrok** was used to tunnel the local FastAPI server over HTTPS/WSS so Twilio could reach `/twiml` and `/ws` in real time. To run that local setup yourself:
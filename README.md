# Wrong Number Heist — Real-Time Voice AI Comedy Game

**Wrong Number Heist** is an interactive, real-time voice-acted comedy game powered by **Twilio ConversationRelay**, **Google Gemini**, **ElevenLabs v4**, **Deepgram Nova-3**, and **FastAPI**.

When you dial the live phone number—or call straight from your browser—you accidentally intercept a frantic wrong-number call from **Rico**, an overconfident amateur thief wedged sideways in an air vent above a billionaire's vault. His actual hacker just quit over $12 of garlic bread, Carl the Night Guard is patrolling below eating loud chips, and you have to guide Rico through a 3-act heist using your **voice**, **silence**, and **phone keypad**.

---

## Try It Live Right Now (Evaluator Quickstart)

Both options below are live 24/7 in the cloud and run the exact same Twilio + Gemini pipeline—no local setup required:

1. **Live Website & Dispatch Console (Recommended for Evaluators):**
   Open **[https://wrong-number-heist.onrender.com/dashboard](https://wrong-number-heist.onrender.com/dashboard)** in Chrome or Edge.
   * **Browser Softphone (WebRTC):** Click **Call Rico** on the right panel to place a real Twilio Voice call using your laptop mic and speakers.
   * **Live Frontend Telemetry:** Watch Rico's live meters (**Rico Panic**, **Guard Alert**, **Partner Bond**), live scrolling transcript, billionaire's sticky-note clue, event log, and real-time SQLite database (`callers` & `call_logs`) update as you talk.
   * **Docked DTMF Keypad:** Punch keypad codes directly on the webpage (`4-8-2-9`, `1`, `2`, `3`) while listening to Rico react live.
   * **Test Returning Memory:** Click **+ New** next to *Caller Identity* to simulate a brand-new caller, or call twice with the same ID to hear Rico remember your name, language, and past ending.

2. **Call From Any Real Phone:**
   Dial **`+1 (762) 341-3467`** from any phone. You can watch your phone call appear live on the [Dispatch Console](https://wrong-number-heist.onrender.com/dashboard) at the same time.

### 60-Second Evaluator Playbook (How to See Every Feature Fast)
1. **Act 1 — Meet Rico & Stealth Silence Test:** Tell Rico your name. As soon as he tells you to stay quiet because Carl the Night Guard is walking past, **stay silent for ~5–8 seconds**. The server automatically detects your silence, drops the vault sticky-note clue on the dashboard, and makes Rico whisper the all-clear. *(Or talk while Carl is there to test live barge-in and watch Guard Alert spike!)*
2. **Bilingual Switching (Optional):** Speak a sentence in **Hindi or Hinglish** at any point—Rico automatically switches into Hinglish and saves your language preference for future calls.
3. **Act 2 — Keypad Vault Puzzle:** Try a wrong 4-digit PIN (like `1-2-3-4`) to trigger a comedy security trap, then punch **`4-8-2-9`** to crack the vault and hear the absurd twist.
4. **Act 3 — Pick Your Ending:** Press **`1`** (*Escape Together*), **`2`** (*Ultimate Betrayal*), or **`3`** (*Yacht Party Chaos Mode*)—or say your choice out loud. Rico performs the finale, saves your ending permanently to SQLite, and hangs up cleanly.

---

## About the Game & Key Features

* **3-Act Dynamic Story & 4 Unlockable Endings:** Progress from **Act 1 (Air Vent)** → **Act 2 (Vault)** → **Act 3 (Final Choice)** to unlock *1. Escape*, *2. Betrayal*, *3. Chaos Mode*, or *4. Busted* (if Guard Alert reaches 100%).
* **Auto-Stealth Silence Detection:** A background async timer tracks silence during guard patrols so callers never get stuck in awkward dead air—staying quiet rewards Partner Bond and reveals clues, while making noise blows cover.
* **Interactive DTMF Keypad & Traps:** Phone keypad tones are captured in real time (`dtmf` events) to disarm lasers, trigger traps on wrong PINs, unlock the vault, and select endings.
* **Expressive Voice Acting & Barge-In:** ElevenLabs v4 renders inline vocal cues (`[whispering]`, `[gasp]`, `[laughs]`, `[fast]`), and interrupting Rico mid-sentence immediately stops his audio and bumps his Panic meter.
* **Automatic English / Hinglish Detection:** Detects Hindi/Hinglish speech dynamically and persists the caller's language preference across sessions.
* **Persistent Cross-Call Memory:** Every caller's name, call count, language, and unlocked endings are stored in SQLite (`callers` and `call_logs`), so returning callers get a customized reunion greeting.

---

## How I Built It

### Tech Stack (Plain-English Overview)

| Component | What It Does |
| :--- | :--- |
| **Twilio Programmable Voice** | Provides the live phone number (`+1 762-341-3467`) and connects both regular phone calls and browser WebRTC calls. |
| **Twilio ConversationRelay** | Real-time voice bridge managing Speech-to-Text, Text-to-Speech, barge-in interruptions, and keypad tones (DTMF) over a single WebSocket (`/ws`). |
| **Deepgram Nova-3** | Live multilingual speech transcription (English + Hindi/Hinglish). |
| **ElevenLabs v4** | Expressive voice synthesis supporting inline acting tags (`[whispering]`, `[gasp]`, `[laughs]`, `[fast]`). |
| **Google Gemini (`gemini-3.5-flash-lite`)** | Powers Rico's real-time improvisation and executes Python game tools (saving names, updating meters, unlocking endings). |
| **FastAPI + Uvicorn** | Lightweight Python backend serving Twilio webhooks (`/twiml`), browser JWT tokens (`/token`), the web dashboard (`/dashboard`), live APIs (`/api/state`, `/api/db`), and the `/ws` call loop. |
| **SQLite (`heist_memory.db`)** | Embedded database storing caller profiles (`callers`) and per-call session history (`call_logs`). |
| **Twilio Voice JS SDK** | Turns `dashboard.html` into a working browser WebRTC softphone with a live DTMF keypad. |

### End-to-End Architecture (Call Flow)

Phone calls and browser calls only differ in how they reach Twilio; once connected, both run the exact same backend pipeline:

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
```

1. **Call Arrives (`POST /twiml`):** FastAPI checks `heist_memory.db` for the caller ID, builds a personalized greeting (new wrong-number caller vs. returning partner in their saved language), and returns `<ConversationRelay>` TwiML pointing to `wss://<PUBLIC_DOMAIN>/ws`.
2. **Real-Time Loop (`WS /ws`):** Twilio streams transcribed speech (`prompt`), keypad presses (`dtmf`), and barge-in interruptions (`interrupt`) as JSON events.
3. **Game Engine & Tools (`tools.py`):** Evaluates language mode, updates Panic/Alert/Bond meters, validates PINs/endings, manages the auto-stealth silence timer, and writes live updates to SQLite.
4. **Live Frontend (`/dashboard`):** Polls `/api/state` and `/api/db` so judges can watch meters, transcripts, event logs, and database rows change in real time.

### Project Folder Structure

```text
├── main.py             # FastAPI server, /twiml & /token routes, /ws real-time loop, stealth timer & Gemini bridge
├── tools.py            # Heist game engine (3 acts, meters, DTMF traps), Hinglish detector, SQLite DB & Gemini tools
├── dashboard.html      # Dispatch Console frontend UI, browser WebRTC dialer/keypad & live SQLite table viewer
├── simulate_call.py    # Local terminal call simulator to test chat, DTMF, and interruptions with zero Twilio credits
├── requirements.txt    # Exact Python packages needed to run locally or deploy to Render
├── .env.example        # Commented template for required environment variables (contains zero real keys)
├── .gitignore          # Blocks .env, heist_memory.db, __pycache__/, and IDE caches from Git
├── .devcontainer/      # Optional VS Code Dev Container setup (Python 3.11)
├── LICENSE             # MIT License
└── README.md           # Project documentation
```

*(Note: `.env` and `heist_memory.db` are created locally at runtime and excluded from Git via `.gitignore`.)*

---

## How to Run & Simulate Locally

### 1. Clone & Install
```bash
git clone https://github.com/ayush6412create/wrong-number-heist.git
cd wrong-number-heist
pip install -r requirements.txt
cp .env.example .env
```
*(On Windows PowerShell, use `Copy-Item .env.example .env` instead of `cp`.)*

Open `.env` and add your keys—**or** set `MOCK_MODE="true"` to test the entire game loop, dashboard, and SQLite database offline with **zero** Gemini or Twilio API calls.

### 2. Option A — Simulate Locally in Your Terminal (No Phone or ngrok Needed)
You can test the complete WebSocket call loop, stealth timer, keypad puzzles, and Dispatch Console locally without spending Twilio minutes:

1. **Terminal 1 (Start the server):**
   ```bash
   python main.py
   ```
2. **Open the live frontend in Chrome:**
   Visit **`http://localhost:8080/dashboard`** to watch the meters, transcript, and database update live.
3. **Terminal 2 (Start the call simulator):**
   ```bash
   python simulate_call.py
   ```
   Type normal messages to talk to Rico, or use built-in simulator commands:
   * `/pin 4829` — Punch a 4-digit keypad code (`4829` unlocks the vault)
   * `/key 1` — Press a single Act 3 ending digit (`1` = Escape, `2` = Betrayal, `3` = Chaos)
   * `/interrupt` — Interrupt Rico mid-sentence
   * `/quit` — Hang up the call

### 3. Option B — Local Live Voice Testing (with ngrok)
During early development and real-time voice testing, **ngrok** was used to tunnel the local FastAPI server over HTTPS/WSS so Twilio could reach `/twiml` and `/ws` directly on a laptop. To reproduce that local voice setup:

1. Fill in your Twilio credentials and `GOOGLE_API_KEY` inside `.env` (with `MOCK_MODE="false"`).
2. **Terminal 1:** Start an HTTPS tunnel on port `8080`:
   ```bash
   ngrok http 8080
   ```
3. Copy the forwarding hostname (without `https://`) into `PUBLIC_DOMAIN` inside `.env`.
4. **Terminal 2:** Start FastAPI (`python main.py`).
5. Point your Twilio Phone Number's incoming Voice Webhook (`POST`) to `https://<your-ngrok-domain>/twiml`, open `http://localhost:8080/dashboard`, and call Rico.

---

## Cloud Deployment (Production on Render — No ngrok Required)

After verifying the full call flow locally with ngrok, the project was deployed to **Render** at **[https://wrong-number-heist.onrender.com](https://wrong-number-heist.onrender.com)** so `+1 (762) 341-3467` and the Dispatch Console stay live 24/7 without keeping a laptop or tunnel running:

1. Connect this GitHub repository to a new **Render Web Service** (`Python 3`).
2. Set **Build Command** to `pip install -r requirements.txt` and **Start Command** to `uvicorn main:app --host 0.0.0.0 --port $PORT`.
3. Add the required Twilio and Gemini keys from `.env.example` in Render's **Environment** tab (`RENDER_EXTERNAL_HOSTNAME` and `PORT` are auto-detected by `main.py`).
4. Switch your Twilio Phone Number's incoming Voice Webhook (`POST`) from the temporary ngrok URL to `[https://wrong-number-heist.onrender.com/twiml](https://wrong-number-heist.onrender.com/twiml)`.
5. **24/7 Keep-Alive (Render Free Tier):** A free 10-minute `GET` monitor pings `[https://wrong-number-heist.onrender.com/api/state](https://wrong-number-heist.onrender.com/api/state)` so the free instance stays warm and never cold-starts during evaluator calls.

---

## How to Scale Beyond Prototype

The current single-container FastAPI + SQLite design is lightweight and ideal for hackathon demos. To scale **Wrong Number Heist** to **thousands of concurrent live calls**, four core upgrades are needed:

* **Horizontal Autoscaling:** Containerize the FastAPI app and run multiple replicas behind a WebSocket-capable load balancer (Kubernetes / Cloud Run / AWS ECS), scaling automatically on active WebSocket count.
* **Shared State in Redis:** Move live call sessions and stealth timers out of local Python RAM into Redis, and push Dispatch Console updates over WebSockets/SSE via Redis Pub/Sub instead of HTTP polling.
* **Managed Distributed Database:** Replace single-file SQLite with a managed database (PostgreSQL with connection pooling or DynamoDB) so thousands of concurrent writes never lock and data persists across container restarts.
* **Production AI & Telephony Security:** Switch to native async Gemini clients with reserved throughput (Vertex AI) to prevent rate limits, and enforce Twilio cryptographic signature verification (`X-Twilio-Signature`) on `/twiml` and `/ws`.

---

## License

This project is open-sourced under the **MIT License** — see the [LICENSE](LICENSE) file for details.
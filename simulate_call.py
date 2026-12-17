"""Local Twilio ConversationRelay Simulator — clean prompt sync, multi-caller testing & auto-hangup."""

import asyncio
import json
import uuid
import websockets


async def run_simulator():
    uri = "ws://localhost:8080/ws"
    call_sid = f"CA_SIM_{uuid.uuid4().hex[:8].upper()}"

    print("\n=== WRONG NUMBER HEIST — LOCAL CALL SIMULATOR ===")
    caller_input = input("Caller phone number [Press Enter for +919876543210]: ").strip()
    caller_number = caller_input if caller_input else "+919876543210"

    print("\nOpen http://localhost:8080/dashboard in Chrome to watch live!")
    print("Commands:")
    print("  Just type text   -> Speak to Rico (English stays English; Hindi/Hinglish flips him!)")
    print("  /pin 4829        -> Punch a 4-digit keypad code (4829 unlocks vault)")
    print("  /key 1           -> Press a single keypad digit (Act 3: 1=Escape, 2=Betray, 3=Chaos)")
    print("  /interrupt       -> Interrupt Rico mid-sentence")
    print("  /quit            -> Hang up the call\n")

    reply_done = asyncio.Event()
    call_ended = asyncio.Event()

    async with websockets.connect(uri) as ws:
        await ws.send(json.dumps({
            "type": "setup",
            "callSid": call_sid,
            "direction": "inbound",
            "from": caller_number,
            "to": "+17372508034",
        }))
        print(f"[CONNECTED] Call={call_sid} | Caller={caller_number}\n")

        async def listen_for_rico():
            buffer = []
            try:
                async for raw in ws:
                    msg = json.loads(raw)
                    mtype = msg.get("type")
                    if mtype == "text":
                        buffer.append(msg.get("token", ""))
                        if msg.get("last"):
                            print(f"\nRICO: {''.join(buffer).strip()}\n")
                            buffer.clear()
                            reply_done.set()
                    elif mtype == "end":
                        handoff = msg.get("handoffData", "{}")
                        print(f"*** [CLICK! RICO HUNG UP THE PHONE] ({handoff}) ***\n")
                        call_ended.set()
                        reply_done.set()
                        break
            except websockets.ConnectionClosed:
                call_ended.set()
                reply_done.set()

        listener = asyncio.create_task(listen_for_rico())

        try:
            pin_buf = ""
            vault_unlocked = False
            while not call_ended.is_set():
                try:
                    user_input = await asyncio.to_thread(input, "YOU > ")
                except (EOFError, KeyboardInterrupt):
                    break
                if call_ended.is_set():
                    break
                cmd = user_input.strip()
                if not cmd:
                    continue
                if cmd == "/quit":
                    break

                reply_done.clear()

                if cmd == "/pin" or cmd.startswith("/pin "):
                    digits = [c for c in cmd[4:].strip() if c.isdigit()]
                    if not digits:
                        print("[Usage: /pin 4829]\n")
                        continue
                    replied = False
                    for d in digits:
                        await ws.send(json.dumps({"type": "dtmf", "digit": d}))
                        if not vault_unlocked:
                            pin_buf += d
                            if len(pin_buf) >= 4:
                                if pin_buf[:4] == "4829":
                                    vault_unlocked = True
                                pin_buf = ""
                                replied = True
                        else:
                            replied = True
                        await asyncio.sleep(0.1)
                    if replied:
                        try:
                            await asyncio.wait_for(reply_done.wait(), timeout=20.0)
                        except asyncio.TimeoutError:
                            pass
                elif cmd == "/key" or cmd.startswith("/key "):
                    digit = cmd[4:].strip()[:1]
                    if not digit.isdigit():
                        print("[Usage: /key 1]\n")
                        continue
                    await ws.send(json.dumps({"type": "dtmf", "digit": digit}))
                    replied = False
                    if not vault_unlocked:
                        pin_buf += digit
                        if len(pin_buf) >= 4:
                            if pin_buf[:4] == "4829":
                                vault_unlocked = True
                            pin_buf = ""
                            replied = True
                    else:
                        replied = True
                    if replied:
                        try:
                            await asyncio.wait_for(reply_done.wait(), timeout=20.0)
                        except asyncio.TimeoutError:
                            pass
                elif cmd == "/interrupt":
                    await ws.send(json.dumps({
                        "type": "interrupt",
                        "utteranceUntilInterrupt": "Shh Carl is right outside",
                    }))
                    try:
                        await asyncio.wait_for(reply_done.wait(), timeout=2.5)
                    except asyncio.TimeoutError:
                        print("[Interrupted Rico — stealth wasn't active, +5 Panic]\n")
                else:
                    await ws.send(json.dumps({
                        "type": "prompt",
                        "voicePrompt": cmd,
                        "lang": "en-US",
                        "last": True,
                    }))
                    try:
                        await asyncio.wait_for(reply_done.wait(), timeout=20.0)
                    except asyncio.TimeoutError:
                        print("[Timed out waiting for Rico]\n")

                # Brief tick to catch an immediate 'end' frame right after Rico's finale
                await asyncio.sleep(0.45)
        finally:
            listener.cancel()
            print("[CALL DISCONNECTED]")


if __name__ == "__main__":
    try:
        asyncio.run(run_simulator())
    except KeyboardInterrupt:
        print("\n[CALL DISCONNECTED]")
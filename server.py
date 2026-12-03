import asyncio
import base64
import io
import traceback
from pathlib import Path

import edge_tts
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from agent import CallSession

app = FastAPI(title="Maple & Fig Voice Receptionist")

VOICE = "en-US-AriaNeural"
BASE_DIR = Path(__file__).resolve().parent


async def synthesize_speech_b64(text: str) -> str:
    """Convert text to MP3 bytes via edge-tts and return a base64 string."""
    communicate = edge_tts.Communicate(text, VOICE)
    buf = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf.write(chunk["data"])
    return base64.b64encode(buf.getvalue()).decode("ascii")


@app.get("/")
async def index():
    return FileResponse(BASE_DIR / "call.html")


@app.websocket("/ws/call")
async def call_socket(ws: WebSocket):
    await ws.accept()
    session = CallSession()
    logged = False

    def finalize_call():
        nonlocal logged
        if not logged and session.messages:
            try:
                session.end_and_log()
            except Exception:
                traceback.print_exc()
            logged = True

    try:
        greeting = "Thank you for calling Maple and Fig. How can I help you today?"
        session.messages.append({"role": "assistant", "text": greeting})
        session.history.append({"role": "assistant", "content": greeting})

        audio_b64 = await synthesize_speech_b64(greeting)
        await ws.send_json({
            "type": "agent_turn",
            "text": greeting,
            "audio_b64": audio_b64,
            "booked": session.booked,
            "cancelled": session.cancelled,
            "reservation_event": session.last_reservation,
        })

        while True:
            data = await ws.receive_json()
            msg_type = data.get("type")

            if msg_type == "hangup":
                finalize_call()
                await ws.send_json({"type": "ended", "outcome": session.outcome})
                break

            if msg_type == "user_speech":
                transcript = (data.get("text") or "").strip()
                if not transcript:
                    continue

                try:
                    reply = await asyncio.to_thread(session.respond, transcript)
                    audio_b64 = await synthesize_speech_b64(reply)
                    await ws.send_json({
                        "type": "agent_turn",
                        "text": reply,
                        "audio_b64": audio_b64,
                        "booked": session.booked,
                        "cancelled": session.cancelled,
                        "reservation_event": session.last_reservation,
                    })
                except Exception as turn_exc:
                    traceback.print_exc()
                    await ws.send_json({"type": "error", "text": str(turn_exc)})

    except WebSocketDisconnect:
        finalize_call()
    except Exception as exc:
        traceback.print_exc()
        finalize_call()
        try:
            await ws.send_json({"type": "error", "text": str(exc)})
        except Exception:
            pass
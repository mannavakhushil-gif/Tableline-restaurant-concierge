import asyncio
import base64
import io
import traceback
from pathlib import Path
from typing import Any

import edge_tts
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from agent import CallSession
from tools import (
    add_menu_item_for_restaurant,
    add_table_for_restaurant,
    create_restaurant_onboarding,
    get_restaurant,
    get_restaurant_data,
    list_restaurants,
    update_reservation_status_for_restaurant,
)

app = FastAPI(title="AI Voice Receptionist Platform")

DEFAULT_VOICE = "en-US-AriaNeural"
BASE_DIR = Path(__file__).resolve().parent


class TableSpec(BaseModel):
    seats: int = 2
    count: int = 2


class MenuItemSpec(BaseModel):
    name: str
    category: str = "Entree"
    price: float = 0.0
    description: str = ""


class OnboardingRequest(BaseModel):
    name: str
    open_time: str = "11:00"
    close_time: str = "22:00"
    last_booking_time: str | None = None
    slot_duration_min: int = 90
    max_party_size: int = 8
    perk_min_party: int = 6
    perk_text: str | None = "free appetizer"
    voice: str = DEFAULT_VOICE
    tables: list[TableSpec] = []
    menu_items: list[MenuItemSpec] = []


async def synthesize_speech_b64(text: str, voice: str = DEFAULT_VOICE) -> str:
    """Convert text to MP3 bytes via edge-tts and return a base64 string."""
    communicate = edge_tts.Communicate(text, voice or DEFAULT_VOICE)
    buf = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf.write(chunk["data"])
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _render_voice_html_for_slug(slug: str, restaurant_name: str) -> str:
    html_path = BASE_DIR / "call.html"
    if not html_path.exists():
        return f"<html><body><h1>{restaurant_name} Voice Receptionist</h1></body></html>"
    html = html_path.read_text(encoding="utf-8")
    safe_name = restaurant_name.replace("&", "&amp;")
    initials = "".join(word[0].upper() for word in restaurant_name.split() if word.isalnum())[:3] or "AI"
    html = html.replace("Maple &amp; Fig", safe_name)
    html = html.replace("Maple & Fig", safe_name)
    html = html.replace("Maple and Fig", safe_name)
    html = html.replace(">M&amp;F<", f">{initials}<")
    html = html.replace(">M&F<", f">{initials}<")
    html = html.replace("/ws/call", f"/ws/{slug}")
    return html


@app.get("/")
async def landing_home():
    landing_path = BASE_DIR / "index.html"
    if landing_path.exists():
        return FileResponse(landing_path)
    return FileResponse(BASE_DIR / "call.html")


@app.get("/register")
@app.get("/setup")
async def register_page():
    reg_path = BASE_DIR / "register.html"
    if reg_path.exists():
        return FileResponse(reg_path)
    setup_path = BASE_DIR / "setup.html"
    if setup_path.exists():
        return FileResponse(setup_path)
    return FileResponse(BASE_DIR / "call.html")


@app.get("/maple-and-fig")
async def maple_and_fig_console():
    return FileResponse(BASE_DIR / "call.html")


@app.get("/api/restaurants")
async def api_list_restaurants():
    return {"restaurants": list_restaurants()}


@app.post("/api/restaurants")
async def api_create_restaurant(payload: OnboardingRequest) -> dict[str, Any]:
    try:
        created = create_restaurant_onboarding(
            name=payload.name,
            open_time=payload.open_time,
            close_time=payload.close_time,
            last_booking_time=payload.last_booking_time,
            slot_duration_min=payload.slot_duration_min,
            max_party_size=payload.max_party_size,
            perk_min_party=payload.perk_min_party,
            perk_text=payload.perk_text,
            voice=payload.voice,
            tables=[t.model_dump() for t in payload.tables],
            menu_items=[m.model_dump() for m in payload.menu_items],
        )
        return created
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/r/{slug}")
async def restaurant_voice_page(slug: str):
    rest = get_restaurant(slug=slug)
    return HTMLResponse(_render_voice_html_for_slug(rest["slug"], rest["name"]))


async def _run_call_session(ws: WebSocket, restaurant_id: int):
    await ws.accept()
    session = CallSession(restaurant_id=restaurant_id)
    voice = session.restaurant.get("voice") or DEFAULT_VOICE
    rest_name = session.restaurant["name"]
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
        greeting = f"Thank you for calling {rest_name}. How can I help you today?"
        session.messages.append({"role": "assistant", "text": greeting})
        session.history.append({"role": "assistant", "content": greeting})

        audio_b64 = await synthesize_speech_b64(greeting, voice=voice)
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
                    audio_b64 = await synthesize_speech_b64(reply, voice=voice)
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


@app.websocket("/ws/call")
async def call_socket_default(ws: WebSocket):
    await _run_call_session(ws, restaurant_id=1)


@app.websocket("/ws/{slug}")
async def call_socket_tenant(ws: WebSocket, slug: str):
    rest = get_restaurant(slug=slug)
    await _run_call_session(ws, restaurant_id=int(rest["id"]))


class AddMenuItemRequest(BaseModel):
    name: str
    category: str = "Entree"
    price: float = 0.0
    description: str = ""


class AddTableRequest(BaseModel):
    seats: int = 2
    count: int = 1


class ReservationStatusRequest(BaseModel):
    status: str


@app.get("/d/{slug}")
@app.get("/db/{slug}")
async def restaurant_database_page(slug: str):
    db_path = BASE_DIR / "database.html"
    if db_path.exists():
        return FileResponse(db_path)
    return HTMLResponse("<h1>Database view missing database.html</h1>")


@app.get("/api/restaurants/{slug}/data")
async def api_restaurant_data(slug: str) -> dict[str, Any]:
    return get_restaurant_data(slug=slug)


@app.post("/api/restaurants/{slug}/menu")
async def api_add_menu_item(slug: str, payload: AddMenuItemRequest) -> dict[str, Any]:
    rest = get_restaurant(slug=slug)
    try:
        item = add_menu_item_for_restaurant(
            restaurant_id=int(rest["id"]),
            name=payload.name,
            category=payload.category,
            price=payload.price,
            description=payload.description,
        )
        return {"success": True, "item": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/restaurants/{slug}/tables")
async def api_add_table(slug: str, payload: AddTableRequest) -> dict[str, Any]:
    rest = get_restaurant(slug=slug)
    added = add_table_for_restaurant(
        restaurant_id=int(rest["id"]),
        seats=payload.seats,
        count=payload.count,
    )
    return {"success": True, "added": added}


@app.patch("/api/restaurants/{slug}/reservations/{reservation_id}")
async def api_update_reservation(
    slug: str,
    reservation_id: int,
    payload: ReservationStatusRequest,
) -> dict[str, Any]:
    rest = get_restaurant(slug=slug)
    try:
        updated = update_reservation_status_for_restaurant(
            restaurant_id=int(rest["id"]),
            reservation_id=reservation_id,
            status=payload.status,
        )
        return {"success": updated}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
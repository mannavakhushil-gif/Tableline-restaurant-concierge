import datetime
import json
import os
import time
from typing import Any

from groq import Groq

import config
from tools import (
    book_table,
    cancel_reservation,
    check_availability,
    find_alternatives,
    get_menu,
    log_call,
)

GROQ_MODEL: str = (
    getattr(config, "GROQ_MODEL", None)
    or getattr(config, "MODEL", None)
    or os.getenv("GROQ_MODEL")
    or "llama-3.3-70b-versatile"
)

FUNCS: dict[str, Any] = {
    "check_availability": check_availability,
    "find_alternatives": find_alternatives,
    "book_table": book_table,
    "cancel_reservation": cancel_reservation,
    "get_menu": get_menu,
}

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "check_availability",
            "description": "Check available tables for a party size on a date at a specific time (90-minute seating).",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "Reservation date in YYYY-MM-DD format"},
                    "time": {"type": "string", "description": "Start time in HH:MM or HH:MM:SS format"},
                    "party_size": {"type": "integer", "description": "Number of guests (1 to 8)"},
                },
                "required": ["date", "time", "party_size"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_alternatives",
            "description": "Find nearby available reservation times on the same date when a requested slot is full.",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "Reservation date in YYYY-MM-DD format"},
                    "time": {"type": "string", "description": "Desired time in HH:MM or HH:MM:SS format"},
                    "party_size": {"type": "integer", "description": "Number of guests (1 to 8)"},
                },
                "required": ["date", "time", "party_size"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "book_table",
            "description": "Book a table after confirming guest name, party size, date, and time with the caller.",
            "parameters": {
                "type": "object",
                "properties": {
                    "guest_name": {"type": "string", "description": "Full or first name of the guest"},
                    "party_size": {"type": "integer", "description": "Number of guests (1 to 8)"},
                    "date": {"type": "string", "description": "Reservation date in YYYY-MM-DD format"},
                    "time": {"type": "string", "description": "Start time in HH:MM or HH:MM:SS format"},
                },
                "required": ["guest_name", "party_size", "date", "time"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_reservation",
            "description": "Cancel an existing confirmed reservation after confirming guest name and booking details.",
            "parameters": {
                "type": "object",
                "properties": {
                    "guest_name": {"type": "string", "description": "Name on the reservation"},
                    "date": {"type": "string", "description": "Reservation date in YYYY-MM-DD format"},
                    "time": {"type": "string", "description": "Reservation start time in HH:MM or HH:MM:SS format"},
                },
                "required": ["guest_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_menu",
            "description": "Look up restaurant menu items, prices, and descriptions, optionally by category.",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "description": "Optional menu category filter"},
                },
                "required": [],
            },
        },
    },
]

OUTCOME_RANK = {
    "no_booking": 0,
    "menu_question": 1,
    "no_availability": 2,
    "cancelled": 3,
    "booked": 4,
}


def build_system_prompt() -> str:
    today = datetime.date.today().isoformat()
    return (
        f"You are the warm, concise phone receptionist for Maple & Fig. Today's date is {today}. "
        "Keep spoken replies brief and natural for voice calls (1-3 sentences when possible). "
        "Restaurant rules: open 11:00 to 22:00, last seating start is 20:30, 90-minute seatings, max party size 8. "
        "Off-peak (< 18:00 or >= 20:30) parties of 6 or more receive a free appetizer. "
        "Always confirm guest name, party size, date, and time before calling book_table, and confirm guest name "
        "(plus date/time if helpful) before calling cancel_reservation. Only one new table booking is allowed per call."
    )


class CallSession:
    def __init__(self, client: Groq | None = None, model: str | None = None):
        api_key = getattr(config, "GROQ_API_KEY", None) or os.getenv("GROQ_API_KEY")
        self.client = client or Groq(api_key=api_key)
        self.model = model or GROQ_MODEL
        self.start_ts = time.monotonic()
        self.messages: list[dict[str, str]] = []
        self.history: list[dict[str, Any]] = [
            {"role": "system", "content": build_system_prompt()}
        ]
        self.booked = False
        self.cancelled = False
        self.last_reservation: dict[str, Any] | None = None
        self.outcome = "no_booking"

    def _update_outcome(self, candidate: str) -> None:
        if OUTCOME_RANK.get(candidate, 0) > OUTCOME_RANK.get(self.outcome, 0):
            self.outcome = candidate

    def _execute_tool(self, name: str, raw_args: str) -> dict[str, Any]:
        try:
            args = json.loads(raw_args) if raw_args else {}
        except json.JSONDecodeError:
            return {"success": False, "error": "Invalid tool arguments."}

        if name == "book_table" and self.booked:
            return {
                "success": False,
                "error": "A reservation has already been booked during this call.",
            }

        fn = FUNCS.get(name)
        if not fn:
            return {"success": False, "error": f"Unknown tool: {name}"}

        result = fn(**args)

        if name == "get_menu":
            self._update_outcome("menu_question")
        elif name == "check_availability" and not result:
            self._update_outcome("no_availability")
        elif name == "book_table" and result.get("success"):
            self.booked = True
            self.last_reservation = {"action": "booked", **result}
            self._update_outcome("booked")
        elif name == "cancel_reservation" and result.get("success"):
            self.cancelled = True
            self.last_reservation = {"action": "cancelled", **result["cancelled"]}
            self._update_outcome("cancelled")

        return result

    def respond(self, user_text: str) -> str:
        clean_input = (user_text or "").strip()
        if not clean_input:
            return "Sorry, I didn't catch that. How can I help you?"

        self.messages.append({"role": "user", "text": clean_input})
        self.history.append({"role": "user", "content": clean_input})

        for _ in range(5):
            completion = self.client.chat.completions.create(
                model=self.model,
                messages=self.history,
                tools=TOOLS,
                tool_choice="auto",
                temperature=0.3,
            )
            msg = completion.choices[0].message
            tool_calls = getattr(msg, "tool_calls", None)

            if tool_calls:
                self.history.append({
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in tool_calls
                    ],
                })

                for tc in tool_calls:
                    tool_result = self._execute_tool(tc.function.name, tc.function.arguments)
                    self.history.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(tool_result),
                    })
                continue

            reply = (msg.content or "").strip() or "Is there anything else I can assist you with?"
            self.messages.append({"role": "assistant", "text": reply})
            self.history.append({"role": "assistant", "content": reply})
            return reply

        fallback = "I'm having trouble completing that right now—would you like to try again?"
        self.messages.append({"role": "assistant", "text": fallback})
        self.history.append({"role": "assistant", "content": fallback})
        return fallback

    def end_and_log(self) -> str:
        duration_sec = max(1, int(time.monotonic() - self.start_ts))
        transcript = "\n".join(
            f"{m['role'].upper()}: {m['text']}" for m in self.messages
        )
        log_call(transcript=transcript, outcome=self.outcome, duration_sec=duration_sec)
        return self.outcome
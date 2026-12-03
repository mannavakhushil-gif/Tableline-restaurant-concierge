import datetime
from contextlib import contextmanager
from typing import Any

import mysql.connector

import config

OPEN_TIME = datetime.time(11, 0)
LAST_BOOKING_TIME = datetime.time(20, 30)
CLOSE_TIME = datetime.time(22, 0)
SLOT_DURATION = datetime.timedelta(minutes=90)
MIN_PARTY_SIZE = 1
MAX_PARTY_SIZE = 8
ACTIVE_STATUSES = ("booked", "confirmed")


def get_connection():
    db_cfg = getattr(config, "DB", None) or getattr(config, "DB_CONFIG", None)
    return mysql.connector.connect(**db_cfg)


@contextmanager
def db_cursor(dictionary: bool = False):
    conn = get_connection()
    cur = conn.cursor(dictionary=dictionary)
    try:
        yield conn, cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def _parse_date(date_str: str) -> datetime.date:
    return datetime.date.fromisoformat(str(date_str).strip())


def _parse_time(time_str: str) -> datetime.time:
    raw = str(time_str).strip()
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.datetime.strptime(raw, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"Invalid time format: {time_str}")


def perk_for(party_size: int, time_str: str) -> str | None:
    """Off-peak (< 18:00 or >= 20:30) party of 6+ gets a free appetizer."""
    t = _parse_time(time_str)
    is_off_peak = t < datetime.time(18, 0) or t >= datetime.time(20, 30)
    if party_size >= 6 and is_off_peak:
        return "free appetizer"
    return None


def _overlaps(
    start_a: datetime.datetime,
    end_a: datetime.datetime,
    start_b: datetime.datetime,
    end_b: datetime.datetime,
) -> bool:
    return start_a < end_b and end_a > start_b


def check_availability(date: str, time: str, party_size: int) -> list[dict[str, Any]]:
    """Return available tables for a 90-minute window starting at `time` on `date`."""
    if not (MIN_PARTY_SIZE <= int(party_size) <= MAX_PARTY_SIZE):
        return []

    res_date = _parse_date(date)
    start_t = _parse_time(time)
    if start_t < OPEN_TIME or start_t > LAST_BOOKING_TIME:
        return []

    req_start = datetime.datetime.combine(res_date, start_t)
    req_end = req_start + SLOT_DURATION
    if req_end.time() > CLOSE_TIME and req_end.date() == res_date:
        return []

    with db_cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            "SELECT id, seats FROM dining_tables WHERE seats >= %s ORDER BY seats ASC, id ASC",
            (int(party_size),),
        )
        tables = cursor.fetchall()

        cursor.execute(
            """
            SELECT table_id, start_time
            FROM reservations
            WHERE res_date = %s AND status IN ('booked', 'confirmed')
            """,
            (res_date,),
        )
        existing = cursor.fetchall()

    available = []
    for tbl in tables:
        tid = tbl["id"]
        busy = False
        for r in existing:
            if r["table_id"] != tid:
                continue
            r_time = (
                r["start_time"]
                if isinstance(r["start_time"], datetime.time)
                else _parse_time(str(r["start_time"]))
            )
            b_start = datetime.datetime.combine(res_date, r_time)
            b_end = b_start + SLOT_DURATION
            if _overlaps(req_start, req_end, b_start, b_end):
                busy = True
                break
        if not busy:
            available.append({"table_id": tid, "seats": tbl["seats"]})

    return available


def find_alternatives(date: str, time: str, party_size: int) -> list[dict[str, Any]]:
    """Find alternative 30-minute times on the same date during open seating hours."""
    if not (MIN_PARTY_SIZE <= int(party_size) <= MAX_PARTY_SIZE):
        return []

    res_date = _parse_date(date)
    base_dt = datetime.datetime.combine(res_date, _parse_time(time))
    open_dt = datetime.datetime.combine(res_date, OPEN_TIME)
    last_dt = datetime.datetime.combine(res_date, LAST_BOOKING_TIME)

    candidates = []
    for offset_mins in (-60, -30, 30, 60, 90):
        cand_dt = base_dt + datetime.timedelta(minutes=offset_mins)
        if open_dt <= cand_dt <= last_dt:
            candidates.append(cand_dt.strftime("%H:%M:%S"))

    seen = set()
    alternatives = []
    for slot_str in candidates:
        if slot_str in seen:
            continue
        seen.add(slot_str)
        if check_availability(date, slot_str, int(party_size)):
            alternatives.append({
                "time": slot_str,
                "perk": perk_for(int(party_size), slot_str),
            })
    return alternatives


def book_table(guest_name: str, party_size: int, date: str, time: str) -> dict[str, Any]:
    """Atomically lock and book a table for 90 minutes with server-side perk calculation."""
    clean_name = (guest_name or "").strip()
    if not clean_name:
        return {"success": False, "error": "Guest name is required."}

    party = int(party_size)
    if not (MIN_PARTY_SIZE <= party <= MAX_PARTY_SIZE):
        return {
            "success": False,
            "error": f"Party size must be between {MIN_PARTY_SIZE} and {MAX_PARTY_SIZE}.",
        }

    res_date = _parse_date(date)
    start_t = _parse_time(time)
    if start_t < OPEN_TIME or start_t > LAST_BOOKING_TIME:
        return {
            "success": False,
            "error": "Reservations are available from 11:00 with last seating at 20:30.",
        }

    req_start = datetime.datetime.combine(res_date, start_t)
    req_end = req_start + SLOT_DURATION
    time_sql = start_t.strftime("%H:%M:%S")
    applied_perk = perk_for(party, time_sql)

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        conn.start_transaction()

        cursor.execute(
            "SELECT id, seats FROM dining_tables WHERE seats >= %s ORDER BY seats ASC, id ASC FOR UPDATE",
            (party,),
        )
        tables = cursor.fetchall()

        cursor.execute(
            """
            SELECT table_id, start_time
            FROM reservations
            WHERE res_date = %s AND status IN ('booked', 'confirmed')
            FOR UPDATE
            """,
            (res_date,),
        )
        existing = cursor.fetchall()

        chosen_table = None
        for tbl in tables:
            tid = tbl["id"]
            conflict = False
            for r in existing:
                if r["table_id"] != tid:
                    continue
                r_time = (
                    r["start_time"]
                    if isinstance(r["start_time"], datetime.time)
                    else _parse_time(str(r["start_time"]))
                )
                b_start = datetime.datetime.combine(res_date, r_time)
                b_end = b_start + SLOT_DURATION
                if _overlaps(req_start, req_end, b_start, b_end):
                    conflict = True
                    break
            if not conflict:
                chosen_table = tbl
                break

        if not chosen_table:
            conn.rollback()
            return {"success": False, "error": "No table available for that time window."}

        cursor.execute(
            """
            INSERT INTO reservations (guest_name, party_size, res_date, start_time, table_id, perk, status)
            VALUES (%s, %s, %s, %s, %s, %s, 'booked')
            """,
            (clean_name, party, res_date, time_sql, chosen_table["id"], applied_perk),
        )
        reservation_id = cursor.lastrowid
        conn.commit()

        return {
            "success": True,
            "reservation_id": reservation_id,
            "guest_name": clean_name,
            "party_size": party,
            "date": str(res_date),
            "time": time_sql,
            "table_id": chosen_table["id"],
            "seats": chosen_table["seats"],
            "perk": applied_perk,
        }
    except Exception as exc:
        conn.rollback()
        return {"success": False, "error": str(exc)}
    finally:
        cursor.close()
        conn.close()


def cancel_reservation(
    guest_name: str,
    date: str | None = None,
    time: str | None = None,
) -> dict[str, Any]:
    """Cancel an active reservation by guest name (and optional date/time)."""
    clean_name = (guest_name or "").strip()
    if not clean_name:
        return {"success": False, "error": "Guest name is required to cancel a reservation."}

    parsed_date = _parse_date(date) if date else None
    parsed_time = _parse_time(time) if time else None

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        conn.start_transaction()

        query = """
            SELECT id, guest_name, party_size, res_date, start_time, table_id, perk
            FROM reservations
            WHERE LOWER(guest_name) = LOWER(%s)
              AND status IN ('booked', 'confirmed')
        """
        params: list[Any] = [clean_name]

        if parsed_date is not None:
            query += " AND res_date = %s"
            params.append(parsed_date)
        if parsed_time is not None:
            query += " AND start_time = %s"
            params.append(parsed_time)

        query += " ORDER BY res_date ASC, start_time ASC FOR UPDATE"
        cursor.execute(query, tuple(params))
        matches = cursor.fetchall()

        if not matches:
            conn.rollback()
            return {
                "success": False,
                "error": f"No active reservation found for {clean_name}.",
            }

        if len(matches) > 1 and parsed_date is None:
            conn.rollback()
            return {
                "success": False,
                "ambiguous": True,
                "matches": [
                    {
                        "id": m["id"],
                        "guest_name": m["guest_name"],
                        "party_size": m["party_size"],
                        "date": str(m["res_date"]),
                        "time": str(m["start_time"]),
                    }
                    for m in matches
                ],
                "error": f"Multiple active reservations found for {clean_name}; ask which date or time they want to cancel.",
            }

        target = matches[0]
        cursor.execute(
            "UPDATE reservations SET status = 'cancelled' WHERE id = %s",
            (target["id"],),
        )
        conn.commit()

        return {
            "success": True,
            "cancelled": {
                "id": target["id"],
                "guest_name": target["guest_name"],
                "party_size": target["party_size"],
                "date": str(target["res_date"]),
                "time": str(target["start_time"]),
                "table_id": target["table_id"],
                "perk": target["perk"],
            },
        }
    except Exception as exc:
        conn.rollback()
        return {"success": False, "error": str(exc)}
    finally:
        cursor.close()
        conn.close()


def get_menu(category: str | None = None) -> list[dict[str, Any]]:
    """Fetch menu items from MySQL, optionally filtered by category."""
    with db_cursor(dictionary=True) as (_, cursor):
        if category and category.strip():
            cursor.execute(
                "SELECT name, category, price, description FROM menu_items WHERE LOWER(category) = LOWER(%s)",
                (category.strip(),),
            )
        else:
            cursor.execute("SELECT name, category, price, description FROM menu_items")
        return cursor.fetchall()


def log_call(
    transcript: str,
    outcome: str,
    duration_sec: int = 0,
    party_size: int | None = None,
    requested_time: str | None = None,
    started_at: datetime.datetime | None = None,
) -> None:
    """Persist a completed call log entry in the `calls` table."""
    start_dt = started_at or datetime.datetime.now()
    parsed_req_time = _parse_time(requested_time) if requested_time else None
    parsed_party = int(party_size) if party_size is not None else None

    with db_cursor() as (_, cursor):
        cursor.execute(
            """
            INSERT INTO calls (started_at, duration_sec, outcome, party_size, requested_time, transcript)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                start_dt,
                int(duration_sec),
                outcome,
                parsed_party,
                parsed_req_time,
                transcript,
            ),
        )
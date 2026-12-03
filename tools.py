import datetime
import re
from contextlib import contextmanager
from typing import Any

import mysql.connector

import config

DEFAULT_RESTAURANT_ID = 1
PLACEHOLDER_NAMES = {
    "[guest_name]",
    "guest_name",
    "<guest_name>",
    "guest",
    "unknown",
    "n/a",
    "none",
    "tbd",
    "name",
}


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


def _to_time(val: Any) -> datetime.time:
    if isinstance(val, datetime.time):
        return val
    if isinstance(val, datetime.timedelta):
        total_sec = int(val.total_seconds())
        hours = (total_sec // 3600) % 24
        minutes = (total_sec % 3600) // 60
        seconds = total_sec % 60
        return datetime.time(hours, minutes, seconds)
    return _parse_time(str(val))


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return slug or "restaurant"


def get_restaurant(restaurant_id: int | None = None, slug: str | None = None) -> dict[str, Any]:
    with db_cursor(dictionary=True) as (_, cursor):
        if slug:
            cursor.execute("SELECT * FROM restaurants WHERE slug = %s LIMIT 1", (slug.strip().lower(),))
            row = cursor.fetchone()
        elif restaurant_id is not None:
            cursor.execute("SELECT * FROM restaurants WHERE id = %s LIMIT 1", (int(restaurant_id),))
            row = cursor.fetchone()
        else:
            cursor.execute("SELECT * FROM restaurants WHERE id = %s LIMIT 1", (DEFAULT_RESTAURANT_ID,))
            row = cursor.fetchone()

        if not row:
            cursor.execute("SELECT * FROM restaurants ORDER BY id ASC LIMIT 1")
            row = cursor.fetchone()

    if not row:
        return {
            "id": DEFAULT_RESTAURANT_ID,
            "slug": "maple-and-fig",
            "name": "Maple & Fig",
            "open_time": datetime.time(11, 0),
            "last_booking_time": datetime.time(20, 30),
            "close_time": datetime.time(22, 0),
            "slot_duration_min": 90,
            "max_party_size": 8,
            "perk_min_party": 6,
            "perk_text": "free appetizer",
            "voice": "en-US-AriaNeural",
        }

    row["open_time"] = _to_time(row["open_time"])
    row["last_booking_time"] = _to_time(row["last_booking_time"])
    row["close_time"] = _to_time(row["close_time"])
    row["slot_duration_min"] = int(row.get("slot_duration_min") or 90)
    row["max_party_size"] = int(row.get("max_party_size") or 8)
    row["perk_min_party"] = int(row.get("perk_min_party") or 6)
    row["voice"] = row.get("voice") or "en-US-AriaNeural"
    return row


def list_restaurants() -> list[dict[str, Any]]:
    with db_cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT id, slug, name, open_time, last_booking_time, close_time,
                   slot_duration_min, max_party_size, perk_min_party, perk_text, voice
            FROM restaurants
            ORDER BY id ASC
            """
        )
        rows = cursor.fetchall()
    for r in rows:
        for k in ("open_time", "last_booking_time", "close_time"):
            if r.get(k) is not None:
                r[k] = _to_time(r[k]).strftime("%H:%M")
    return rows


def create_restaurant_onboarding(
    name: str,
    open_time: str = "11:00",
    close_time: str = "22:00",
    last_booking_time: str | None = None,
    slot_duration_min: int = 90,
    max_party_size: int = 8,
    perk_min_party: int = 6,
    perk_text: str | None = "free appetizer",
    voice: str = "en-US-AriaNeural",
    tables: list[dict[str, int]] | None = None,
    menu_items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Restaurant name is required.")

    open_t = _parse_time(open_time)
    close_t = _parse_time(close_time)
    slot_mins = max(30, min(240, int(slot_duration_min or 90)))
    if last_booking_time:
        last_t = _parse_time(last_booking_time)
    else:
        close_dt = datetime.datetime.combine(datetime.date.today(), close_t)
        last_t = (close_dt - datetime.timedelta(minutes=slot_mins)).time()

    clean_perk_text = (perk_text or "").strip() or None
    clean_voice = (voice or "en-US-AriaNeural").strip()

    table_specs = tables if tables else [
        {"seats": 2, "count": 2},
        {"seats": 4, "count": 2},
        {"seats": 6, "count": 1},
    ]
    computed_max_seats = max(
        [int(max_party_size or 8)]
        + [int(t.get("seats", 2)) for t in table_specs if int(t.get("count", 0)) > 0]
    )

    base_slug = _slugify(clean_name)

    with db_cursor(dictionary=True) as (_, cursor):
        slug = base_slug
        suffix = 2
        while True:
            cursor.execute("SELECT id FROM restaurants WHERE slug = %s", (slug,))
            if not cursor.fetchone():
                break
            slug = f"{base_slug}-{suffix}"
            suffix += 1

        cursor.execute(
            """
            INSERT INTO restaurants (
                slug, name, open_time, last_booking_time, close_time,
                slot_duration_min, max_party_size, perk_min_party, perk_text, voice
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                slug,
                clean_name,
                open_t.strftime("%H:%M:%S"),
                last_t.strftime("%H:%M:%S"),
                close_t.strftime("%H:%M:%S"),
                slot_mins,
                computed_max_seats,
                int(perk_min_party or 6),
                clean_perk_text,
                clean_voice,
            ),
        )
        restaurant_id = cursor.lastrowid

        inserted_tables = 0
        for spec in table_specs:
            seats = max(1, int(spec.get("seats", 2)))
            count = max(0, min(50, int(spec.get("count", 0))))
            for _ in range(count):
                cursor.execute(
                    "INSERT INTO dining_tables (restaurant_id, seats) VALUES (%s, %s)",
                    (restaurant_id, seats),
                )
                inserted_tables += 1

        inserted_menu = 0
        for item in (menu_items or []):
            item_name = (item.get("name") or "").strip()
            if not item_name:
                continue
            category = (item.get("category") or "Entree").strip()
            price_val = item.get("price")
            try:
                price = float(price_val) if price_val not in (None, "") else 0.0
            except (TypeError, ValueError):
                price = 0.0
            desc = (item.get("description") or "").strip()
            try:
                cursor.execute(
                    """
                    INSERT INTO menu_items (restaurant_id, name, category, price, description)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (restaurant_id, item_name, category, price, desc),
                )
            except mysql.connector.Error as err:
                if getattr(err, "errno", None) == 1054:
                    cursor.execute(
                        """
                        INSERT INTO menu_items (restaurant_id, name, category, price)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (restaurant_id, item_name, category, price),
                    )
                else:
                    raise
            inserted_menu += 1

    return {
        "restaurant_id": restaurant_id,
        "slug": slug,
        "name": clean_name,
        "voice_url": f"/r/{slug}",
        "tables_created": inserted_tables,
        "menu_items_created": inserted_menu,
    }


def perk_for(
    party_size: int,
    time_str: str,
    restaurant_id: int = DEFAULT_RESTAURANT_ID,
) -> str | None:
    """Off-peak (< 18:00 or >= 20:30) party meeting perk threshold gets restaurant perk."""
    rest = get_restaurant(restaurant_id=restaurant_id)
    if not rest.get("perk_text"):
        return None
    t = _parse_time(time_str)
    is_off_peak = t < datetime.time(18, 0) or t >= datetime.time(20, 30)
    if int(party_size) >= rest["perk_min_party"] and is_off_peak:
        return rest["perk_text"]
    return None


def _overlaps(
    start_a: datetime.datetime,
    end_a: datetime.datetime,
    start_b: datetime.datetime,
    end_b: datetime.datetime,
) -> bool:
    return start_a < end_b and end_a > start_b


def check_availability(
    date: str,
    time: str,
    party_size: int,
    restaurant_id: int = DEFAULT_RESTAURANT_ID,
) -> list[dict[str, Any]]:
    """Return available tables for a restaurant's seating window starting at `time` on `date`."""
    rest = get_restaurant(restaurant_id=restaurant_id)
    party = int(party_size)
    if not (1 <= party <= rest["max_party_size"]):
        return []

    res_date = _parse_date(date)
    start_t = _parse_time(time)
    if start_t < rest["open_time"] or start_t > rest["last_booking_time"]:
        return []

    slot_delta = datetime.timedelta(minutes=rest["slot_duration_min"])
    req_start = datetime.datetime.combine(res_date, start_t)
    req_end = req_start + slot_delta
    if req_end.time() > rest["close_time"] and req_end.date() == res_date:
        return []

    with db_cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT id, seats
            FROM dining_tables
            WHERE restaurant_id = %s AND seats >= %s
            ORDER BY seats ASC, id ASC
            """,
            (rest["id"], party),
        )
        tables = cursor.fetchall()

        cursor.execute(
            """
            SELECT table_id, start_time
            FROM reservations
            WHERE restaurant_id = %s AND res_date = %s AND status IN ('booked', 'confirmed')
            """,
            (rest["id"], res_date),
        )
        existing = cursor.fetchall()

    available = []
    for tbl in tables:
        tid = tbl["id"]
        busy = False
        for r in existing:
            if r["table_id"] != tid:
                continue
            r_time = _to_time(r["start_time"])
            b_start = datetime.datetime.combine(res_date, r_time)
            b_end = b_start + slot_delta
            if _overlaps(req_start, req_end, b_start, b_end):
                busy = True
                break
        if not busy:
            available.append({"table_id": tid, "seats": tbl["seats"]})

    return available


def find_alternatives(
    date: str,
    time: str,
    party_size: int,
    restaurant_id: int = DEFAULT_RESTAURANT_ID,
) -> list[dict[str, Any]]:
    """Find alternative 30-minute times on the same date during open seating hours."""
    rest = get_restaurant(restaurant_id=restaurant_id)
    party = int(party_size)
    if not (1 <= party <= rest["max_party_size"]):
        return []

    res_date = _parse_date(date)
    base_dt = datetime.datetime.combine(res_date, _parse_time(time))
    open_dt = datetime.datetime.combine(res_date, rest["open_time"])
    last_dt = datetime.datetime.combine(res_date, rest["last_booking_time"])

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
        if check_availability(date, slot_str, party, restaurant_id=rest["id"]):
            alternatives.append({
                "time": slot_str,
                "perk": perk_for(party, slot_str, restaurant_id=rest["id"]),
            })
    return alternatives


def book_table(
    guest_name: str,
    party_size: int,
    date: str,
    time: str,
    restaurant_id: int = DEFAULT_RESTAURANT_ID,
) -> dict[str, Any]:
    """Atomically lock and book a table with server-side perk calculation."""
    clean_name = (guest_name or "").strip()
    if not clean_name or clean_name.lower() in PLACEHOLDER_NAMES:
        return {
            "success": False,
            "error": "Please ask the caller for their actual name before calling book_table.",
        }

    rest = get_restaurant(restaurant_id=restaurant_id)
    party = int(party_size)
    if not (1 <= party <= rest["max_party_size"]):
        return {
            "success": False,
            "error": f"Party size must be between 1 and {rest['max_party_size']}.",
        }

    res_date = _parse_date(date)
    start_t = _parse_time(time)
    if start_t < rest["open_time"] or start_t > rest["last_booking_time"]:
        return {
            "success": False,
            "error": (
                f"Reservations are available from {rest['open_time'].strftime('%H:%M')} "
                f"with last seating at {rest['last_booking_time'].strftime('%H:%M')}."
            ),
        }

    slot_delta = datetime.timedelta(minutes=rest["slot_duration_min"])
    req_start = datetime.datetime.combine(res_date, start_t)
    req_end = req_start + slot_delta
    time_sql = start_t.strftime("%H:%M:%S")
    applied_perk = perk_for(party, time_sql, restaurant_id=rest["id"])

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        conn.start_transaction()

        cursor.execute(
            """
            SELECT id, seats
            FROM dining_tables
            WHERE restaurant_id = %s AND seats >= %s
            ORDER BY seats ASC, id ASC FOR UPDATE
            """,
            (rest["id"], party),
        )
        tables = cursor.fetchall()

        cursor.execute(
            """
            SELECT table_id, start_time
            FROM reservations
            WHERE restaurant_id = %s AND res_date = %s AND status IN ('booked', 'confirmed')
            FOR UPDATE
            """,
            (rest["id"], res_date),
        )
        existing = cursor.fetchall()

        chosen_table = None
        for tbl in tables:
            tid = tbl["id"]
            conflict = False
            for r in existing:
                if r["table_id"] != tid:
                    continue
                r_time = _to_time(r["start_time"])
                b_start = datetime.datetime.combine(res_date, r_time)
                b_end = b_start + slot_delta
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
            INSERT INTO reservations (restaurant_id, guest_name, party_size, res_date, start_time, table_id, perk, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'booked')
            """,
            (rest["id"], clean_name, party, res_date, time_sql, chosen_table["id"], applied_perk),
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
    restaurant_id: int = DEFAULT_RESTAURANT_ID,
) -> dict[str, Any]:
    """Cancel an active reservation for a restaurant by guest name (and optional date/time)."""
    clean_name = (guest_name or "").strip()
    if not clean_name or clean_name.lower() in PLACEHOLDER_NAMES:
        return {"success": False, "error": "Please ask the caller for their actual name to cancel."}

    rest = get_restaurant(restaurant_id=restaurant_id)
    parsed_date = _parse_date(date) if date else None
    parsed_time = _parse_time(time) if time else None

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        conn.start_transaction()

        query = """
            SELECT id, guest_name, party_size, res_date, start_time, table_id, perk
            FROM reservations
            WHERE restaurant_id = %s
              AND LOWER(guest_name) = LOWER(%s)
              AND status IN ('booked', 'confirmed')
        """
        params: list[Any] = [rest["id"], clean_name]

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

        target = matches[0]
        cursor.execute(
            "UPDATE reservations SET status = 'cancelled' WHERE id = %s",
            (target["id"],),
        )
        conn.commit()

        cancelled_info = {
            "reservation_id": target["id"],
            "guest_name": target["guest_name"],
            "party_size": target["party_size"],
            "date": str(target["res_date"]),
            "time": _to_time(target["start_time"]).strftime("%H:%M:%S"),
            "table_id": target["table_id"],
            "perk": target["perk"],
            "status": "cancelled",
        }
        return {"success": True, "cancelled": cancelled_info}
    except Exception as exc:
        conn.rollback()
        return {"success": False, "error": str(exc)}
    finally:
        cursor.close()
        conn.close()


def get_menu(
    category: str | None = None,
    restaurant_id: int = DEFAULT_RESTAURANT_ID,
) -> list[dict[str, Any]]:
    """Look up menu items for a restaurant, optionally filtered by category."""
    rest = get_restaurant(restaurant_id=restaurant_id)
    with db_cursor(dictionary=True) as (_, cursor):
        if category and category.strip():
            try:
                cursor.execute(
                    """
                    SELECT name, category, price, description
                    FROM menu_items
                    WHERE restaurant_id = %s AND LOWER(category) LIKE LOWER(%s)
                    ORDER BY category ASC, name ASC
                    """,
                    (rest["id"], f"%{category.strip()}%"),
                )
            except mysql.connector.Error as err:
                if getattr(err, "errno", None) == 1054:
                    cursor.execute(
                        """
                        SELECT name, category, price
                        FROM menu_items
                        WHERE restaurant_id = %s AND LOWER(category) LIKE LOWER(%s)
                        ORDER BY category ASC, name ASC
                        """,
                        (rest["id"], f"%{category.strip()}%"),
                    )
                else:
                    raise
        else:
            try:
                cursor.execute(
                    """
                    SELECT name, category, price, description
                    FROM menu_items
                    WHERE restaurant_id = %s
                    ORDER BY category ASC, name ASC
                    """,
                    (rest["id"],),
                )
            except mysql.connector.Error as err:
                if getattr(err, "errno", None) == 1054:
                    cursor.execute(
                        """
                        SELECT name, category, price
                        FROM menu_items
                        WHERE restaurant_id = %s
                        ORDER BY category ASC, name ASC
                        """,
                        (rest["id"],),
                    )
                else:
                    raise
        rows = cursor.fetchall()

    for r in rows:
        if r.get("price") is not None:
            r["price"] = float(r["price"])
    return rows


def log_call(
    transcript: str,
    outcome: str,
    duration_sec: int,
    party_size: int | None = None,
    requested_time: str | None = None,
    restaurant_id: int = DEFAULT_RESTAURANT_ID,
) -> int:
    """Log a completed call to the `calls` table."""
    rest = get_restaurant(restaurant_id=restaurant_id)
    req_t = _parse_time(requested_time).strftime("%H:%M:%S") if requested_time else None
    started_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with db_cursor(dictionary=False) as (_, cursor):
        cursor.execute(
            """
            INSERT INTO calls (restaurant_id, started_at, duration_sec, outcome, party_size, requested_time, transcript)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (rest["id"], started_at, int(duration_sec), outcome, party_size, req_t, transcript),
        )
        return int(cursor.lastrowid)


def get_restaurant_data(restaurant_id: int | None = None, slug: str | None = None) -> dict[str, Any]:
    """Return restaurant profile, tables, reservations, menu items, and call logs scoped to one restaurant."""
    rest = get_restaurant(restaurant_id=restaurant_id, slug=slug)
    rid = int(rest["id"])

    with db_cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT id, seats
            FROM dining_tables
            WHERE restaurant_id = %s
            ORDER BY seats ASC, id ASC
            """,
            (rid,),
        )
        tables = cursor.fetchall()

        cursor.execute(
            """
            SELECT id, guest_name, party_size, res_date, start_time, table_id, perk, status
            FROM reservations
            WHERE restaurant_id = %s
            ORDER BY res_date DESC, start_time DESC, id DESC
            """,
            (rid,),
        )
        reservations = cursor.fetchall()
        for r in reservations:
            r["res_date"] = str(r["res_date"])
            if r.get("start_time") is not None:
                r["start_time"] = _to_time(r["start_time"]).strftime("%H:%M:%S")

        try:
            cursor.execute(
                """
                SELECT id, name, category, price, description
                FROM menu_items
                WHERE restaurant_id = %s
                ORDER BY category ASC, name ASC
                """,
                (rid,),
            )
        except mysql.connector.Error as err:
            if getattr(err, "errno", None) == 1054:
                cursor.execute(
                    """
                    SELECT id, name, category, price
                    FROM menu_items
                    WHERE restaurant_id = %s
                    ORDER BY category ASC, name ASC
                    """,
                    (rid,),
                )
            else:
                raise
        menu_items = cursor.fetchall()
        for m in menu_items:
            if m.get("price") is not None:
                m["price"] = float(m["price"])

        cursor.execute(
            """
            SELECT id, started_at, duration_sec, outcome, party_size, requested_time, transcript
            FROM calls
            WHERE restaurant_id = %s
            ORDER BY id DESC
            LIMIT 50
            """,
            (rid,),
        )
        calls = cursor.fetchall()
        for c in calls:
            if c.get("started_at") is not None:
                c["started_at"] = str(c["started_at"])
            if c.get("requested_time") is not None:
                c["requested_time"] = _to_time(c["requested_time"]).strftime("%H:%M:%S")

    profile = {
        "id": rid,
        "slug": rest["slug"],
        "name": rest["name"],
        "open_time": rest["open_time"].strftime("%H:%M"),
        "last_booking_time": rest["last_booking_time"].strftime("%H:%M"),
        "close_time": rest["close_time"].strftime("%H:%M"),
        "slot_duration_min": rest["slot_duration_min"],
        "max_party_size": rest["max_party_size"],
        "perk_min_party": rest["perk_min_party"],
        "perk_text": rest.get("perk_text"),
        "voice": rest.get("voice"),
    }

    return {
        "restaurant": profile,
        "tables": tables,
        "reservations": reservations,
        "menu_items": menu_items,
        "calls": calls,
    }


def add_menu_item_for_restaurant(
    restaurant_id: int,
    name: str,
    category: str = "Entree",
    price: float = 0.0,
    description: str = "",
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Dish name is required.")
    clean_cat = (category or "Entree").strip() or "Entree"
    clean_price = float(price or 0.0)
    clean_desc = (description or "").strip()

    with db_cursor(dictionary=False) as (_, cursor):
        try:
            cursor.execute(
                """
                INSERT INTO menu_items (restaurant_id, name, category, price, description)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (int(restaurant_id), clean_name, clean_cat, clean_price, clean_desc),
            )
        except mysql.connector.Error as err:
            if getattr(err, "errno", None) == 1054:
                cursor.execute(
                    """
                    INSERT INTO menu_items (restaurant_id, name, category, price)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (int(restaurant_id), clean_name, clean_cat, clean_price),
                )
            else:
                raise
        new_id = int(cursor.lastrowid)

    return {"id": new_id, "name": clean_name, "category": clean_cat, "price": clean_price}


def add_table_for_restaurant(restaurant_id: int, seats: int, count: int = 1) -> int:
    seat_val = max(1, min(24, int(seats)))
    cnt_val = max(1, min(50, int(count)))
    with db_cursor(dictionary=False) as (_, cursor):
        for _ in range(cnt_val):
            cursor.execute(
                "INSERT INTO dining_tables (restaurant_id, seats) VALUES (%s, %s)",
                (int(restaurant_id), seat_val),
            )
    return cnt_val


def update_reservation_status_for_restaurant(
    restaurant_id: int,
    reservation_id: int,
    status: str,
) -> bool:
    clean_status = (status or "").strip().lower()
    if clean_status not in ("booked", "confirmed", "cancelled", "completed", "no_show"):
        raise ValueError("Invalid reservation status.")
    with db_cursor(dictionary=False) as (_, cursor):
        cursor.execute(
            "UPDATE reservations SET status = %s WHERE id = %s AND restaurant_id = %s",
            (clean_status, int(reservation_id), int(restaurant_id)),
        )
        return cursor.rowcount > 0
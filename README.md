# TableLine — Multi-Tenant AI Voice Receptionist & Reservation Platform

TableLine is a full-stack, multi-tenant voice AI platform built for independent restaurants. Any restaurant can self-onboard in minutes—configuring service hours, table capacities, seating turn times, off-peak incentives, and menu items—to immediately launch its own live voice concierge (`/r/<slug>`), web owner database console (`/d/<slug>`), and multi-tenant Streamlit operations dashboard (`app.py`).

---

## Core Features

- **Self-Serve Restaurant Onboarding (`/register`):** Owners configure restaurant name, opening/closing hours, table turn times, off-peak incentive rules, table counts and seat capacities, host voice (`Edge-TTS`), and menu items—generating both a live voice link and an isolated database link upon submission.
- **Real-Time Voice & Chat Concierge (`/r/<slug>` & `/ws/<slug>`):** Full-duplex WebSocket pipeline pairing browser speech recognition (`Web Speech API`), Groq LLM tool calling, and neural voice synthesis (`Edge-TTS`), dynamically hydrated per tenant.
- **Deterministic Floor Math & Atomic SQL Locking:** Availability and bookings are enforced in Python + MySQL using row-level locks (`SELECT ... FOR UPDATE`), preventing race-condition double bookings, validating turn-time overlaps and party limits, and computing off-peak perks server-side.
- **Smart Slot Recovery & Cancellations:** Automatically checks nearby 30-minute windows with off-peak incentives when prime-time slots are full, answers dish/category menu questions, and frees tables immediately upon cancellation.
- **Per-Restaurant Owner Database (`/d/<slug>`):** Live web console scoped by `restaurant_id` to view KPIs, manage or cancel reservations, add tables or menu items, and inspect call transcripts.
- **Multi-Tenant Streamlit Analytics Dashboard (`app.py`):** Interactive operations dashboard with a sidebar restaurant switcher, conversion rate metrics, call outcome charts, transcript viewer, and floor/menu management tools.

---

## Tech Stack

- **Backend:** Python 3.13, FastAPI, WebSockets, Uvicorn
- **Database:** MySQL (`restaurants`, `dining_tables`, `reservations`, `menu_items`, `calls`)
- **AI & Voice:** Groq LLM (tool-calling orchestration), `edge-tts` (neural speech), Web Speech API
- **Frontend & Analytics:** Vanilla HTML/CSS/JS (`index.html`, `register.html`, `call.html`, `database.html`), Streamlit, Pandas

---

## Repository Structure

```text
├── server.py               # FastAPI server, onboarding endpoints, tenant routes & WebSockets
├── agent.py                # Tenant-aware Groq LLM conversation loop & tool dispatcher
├── tools.py                # Atomic MySQL queries, floor availability math & onboarding logic
├── migrate_multitenant.py  # Idempotent schema migration adding multi-tenant support
├── index.html              # Product overview, problem breakdown & live restaurant directory
├── register.html           # 3-step self-serve restaurant onboarding page
├── call.html               # Live voice & chat receptionist interface
├── database.html           # Per-restaurant web database console (bookings, tables, menu, calls)
├── app.py                  # Multi-tenant Streamlit analytics & operations dashboard
└── config.example.py       # Template for MySQL & Groq API credentials
```

---

## Local Setup & Run

1. **Clone the repository and install dependencies:**
   ```bash
   git clone https://github.com/mannavakhushil-gif/maple-and-fig-voice-agent.git
   cd maple-and-fig-voice-agent
   pip install fastapi uvicorn mysql-connector-python groq edge-tts pydantic streamlit pandas
   ```

2. **Configure local credentials:**
   Copy `config.example.py` to `config.py` and add your MySQL credentials and `GROQ_API_KEY` (`config.py` is excluded via `.gitignore`):
   ```python
   DB = {
       "host": "localhost",
       "user": "root",
       "password": "YOUR_MYSQL_PASSWORD",
       "database": "restaurant_ai",
   }

   GROQ_API_KEY = "YOUR_GROQ_API_KEY"
   GROQ_MODEL = "llama-3.3-70b-versatile"
   ```

3. **Run the multi-tenant database migration:**
   ```bash
   python3 migrate_multitenant.py
   ```

4. **Start the FastAPI server and Streamlit dashboard:**
   ```bash
   # Terminal 1 — FastAPI voice & web platform
   uvicorn server:app --reload

   # Terminal 2 — Multi-tenant Streamlit analytics dashboard
   streamlit run app.py
   ```

5. **Open in your browser:**
   - **Landing Page:** `http://127.0.0.1:8000`
   - **Register a Restaurant:** `http://127.0.0.1:8000/register`
   - **Demo Voice Receptionist:** `http://127.0.0.1:8000/r/maple-and-fig`
   - **Demo Owner Database:** `http://127.0.0.1:8000/d/maple-and-fig`
   - **Streamlit Analytics Dashboard:** `http://localhost:8501`

---

## Enquiries & Contact

- **Email:** mannavakhushil@gmail.com
- **Phone:** +1 (943) 204-2198

  <img width="1455" height="764" alt="Screenshot 2026-12-03 at 7 41 10 PM" src="https://github.com/user-attachments/assets/bfcd1151-6666-4a9b-9c86-771736b2e6d5" />
<img width="1436" height="741" alt="Screenshot 2026-12-03 at 5 34 47 PM" src="https://github.com/user-attachments/assets/c0e231e5-b8e1-4f45-a77b-491bfef764c5" />
<img width="1449" height="775" alt="Screenshot 2026-12-03 at 7 44 48 PM" src="https://github.com/user-attachments/assets/7d51a6bb-8567-4209-be76-0601689f9b40" />
<img width="1450" height="748" alt="Screenshot 2026-12-03 at 7 42 52 PM" src="https://github.com/user-attachments/assets/f3ffaa99-48f4-4231-aa12-863db1355573" />



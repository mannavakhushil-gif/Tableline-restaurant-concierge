
# Maple & Fig — AI Voice Receptionist & Reservation System

A full-stack AI restaurant voice concierge and operations dashboard for **Maple & Fig**, built with **FastAPI**, **WebSockets**, **Groq LLM tool-calling**, **Edge TTS**, **MySQL**, and **Streamlit**.

## Features

- **Real-Time Voice & Text Console (`call.html` + `server.py`):**
  - Browser speech recognition (Web Speech API) and neural voice synthesis (`edge-tts`) streamed over WebSockets.
  - Interactive quick-action prompts, live booking/cancellation banners, and mute/hang-up controls.
- **Autonomous LLM Tool-Calling (`agent.py` + `tools.py`):**
  - Checks 90-minute table availability across party sizes (`1–8` guests) and operating hours (`11:00–22:00`, last seating at `20:30`).
  - Suggests nearby alternative time slots when requested times are full.
  - Books and cancels reservations atomically using MySQL row-level locking (`FOR UPDATE`) and applies off-peak perks (`free appetizer` for parties of 6+ before `18:00` or at/after `20:30`).
  - Answers menu questions from the `menu_items` table and logs call transcripts and outcomes to MySQL (`calls`).
- **Operations Dashboard (`app.py`):**
  - Streamlit interface displaying live KPIs (total bookings, calls logged, booking rate), active reservations, call transcripts, and a simulated caller chat mode.

## Tech Stack

- **Backend & Voice Server:** Python 3.13, FastAPI, Uvicorn, WebSockets, `edge-tts`
- **LLM & Tool Orchestration:** Groq Python SDK (`openai/gpt-oss-120b`)
- **Database:** MySQL (`mysql-connector-python`)
- **Dashboard & Testing:** Streamlit, `pytest`

## Project Structure

```text
├── agent.py            # CallSession state machine & Groq tool-calling loop
├── app.py              # Streamlit dashboard & simulated chat interface
├── call.html           # Browser live voice & text console UI
├── config.example.py   # Template for database & Groq API credentials
├── server.py           # FastAPI WebSocket server & edge-tts audio pipeline
└── tools.py            # MySQL queries, locking, availability, booking, cancellation & logging

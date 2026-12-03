import streamlit as st

from agent import CallSession
import tools

st.set_page_config(page_title="Maple & Fig", page_icon="🍽️", layout="wide")

st.markdown("""
<style>
.hero {background: linear-gradient(135deg, #7C2D12, #C2410C); color: white;
       padding: 1.4rem 1.8rem; border-radius: 16px; margin-bottom: 1rem;}
.hero h1 {margin: 0; font-size: 2rem; color: white;}
.hero p {margin: 0.3rem 0 0 0; opacity: 0.9;}
[data-testid="stMetric"] {background: #FFFFFF; border: 1px solid #EADBC8;
       border-radius: 14px; padding: 12px 16px;}
[data-testid="stChatMessage"] {border-radius: 14px; padding: 0.6rem 0.9rem;
       margin-bottom: 0.4rem;}
</style>
""", unsafe_allow_html=True)


def get_reservations():
    with tools.db_cursor(dictionary=True) as (_, cur):
        cur.execute(
            "SELECT id, table_id, guest_name, party_size, res_date, start_time, perk, status "
            "FROM reservations ORDER BY res_date, start_time"
        )
        return cur.fetchall()


def get_calls():
    with tools.db_cursor(dictionary=True) as (_, cur):
        cur.execute(
            "SELECT id, started_at, outcome, party_size, requested_time, duration_sec "
            "FROM calls ORDER BY id DESC"
        )
        return cur.fetchall()


def get_stats():
    with tools.db_cursor() as (_, cur):
        cur.execute("SELECT COUNT(*) FROM reservations WHERE status = 'booked'")
        bookings = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*), SUM(outcome = 'booked') FROM calls")
        total_calls, booked_calls = cur.fetchone()
    total_calls = total_calls or 0
    booked_calls = int(booked_calls or 0)
    rate = round(100 * booked_calls / total_calls) if total_calls else 0
    return bookings, total_calls, rate


if "session" not in st.session_state:
    st.session_state.session = CallSession()

session = st.session_state.session

st.markdown(
    '<div class="hero"><h1>Maple &amp; Fig</h1>'
    '<p>AI receptionist: answers calls, books tables, and answers menu questions</p></div>',
    unsafe_allow_html=True,
)

prompt = st.chat_input("Type as the caller...")
if prompt:
    with st.spinner("Agent is thinking..."):
        try:
            session.respond(prompt)
        except Exception as e:
            session.messages.append({"role": "assistant", "text": f"Error: {e}"})

bookings, total_calls, rate = get_stats()
c1, c2, c3 = st.columns(3)
c1.metric("Bookings", bookings)
c2.metric("Calls logged", total_calls)
c3.metric("Booking rate", f"{rate}%")

tab_call, tab_res, tab_log = st.tabs(["Live call", "Reservations", "Call log"])

with tab_call:
    if not session.messages:
        st.info("Type a message below as if you were calling the restaurant.")
    for m in session.messages:
        avatar = "🍽️" if m["role"] == "assistant" else "📞"
        with st.chat_message(m["role"], avatar=avatar):
            st.write(m["text"])

    if st.button("End call and save log", type="primary") and session.messages:
        session.end_and_log()
        st.rerun()

with tab_res:
    st.dataframe(get_reservations(), width="stretch", hide_index=True)

with tab_log:
    st.dataframe(get_calls(), width="stretch", hide_index=True)
"""app.py - EV Pit Wall. Run: streamlit run app.py"""
import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from engine import DEFAULT_PARAMS, load_trip, load_trip_cached, plan_trip, read_cached_trip, save_trip
from risk import fmt_hours, fmt_pct
from whatif import HELP, compare, describe_stops, explain_plan, parse_whatif

st.set_page_config(page_title="EV Pit Wall", page_icon="🏁", layout="wide")

# ---------------- Sidebar ----------------
with st.sidebar:
    st.header("🏁 Race setup")
    from_name = st.text_input("From", "Delhi")
    to_name = st.text_input("To", "Chandigarh")
    start_pct = st.slider("Starting battery (%)", 20, 100, int(DEFAULT_PARAMS["start_soc"] * 100), step=5)
    speed = st.slider("Cruise speed (km/h)", 60, 120, DEFAULT_PARAMS["speed"], step=5)
    demo_mode = st.checkbox("Demo mode (use saved route, no internet needed)")
    plan_clicked = st.button("Plan trip", type="primary", use_container_width=True)
    st.caption(f"Car: {DEFAULT_PARAMS['car']}")


def get_trip(from_name, to_name, demo_mode):
    """Returns (trip, message). Live first; the saved copy if the internet fails."""
    if demo_mode:
        return load_trip_cached(from_name, to_name), "Demo mode: using the saved route."
    try:
        trip = load_trip(from_name, to_name)
        save_trip(trip, from_name, to_name)  # keep a copy for bad wifi later
        return trip, None
    except ValueError:
        raise  # place or route not found: show the real reason
    except Exception:
        trip = read_cached_trip(from_name, to_name)
        if trip is None:
            raise
        return trip, "Internet problem, so I used the saved copy of this route."


if plan_clicked:
    params = dict(DEFAULT_PARAMS, start_soc=start_pct / 100, speed=speed)
    with st.spinner("Pit wall is calculating the strategy..."):
        try:
            trip, message = get_trip(from_name, to_name, demo_mode)
            st.session_state.trip = trip
            st.session_state.message = message
            st.session_state.base = plan_trip(trip, params)
            st.session_state.chat = []
        except ValueError as e:
            st.error(str(e))
        except Exception as e:
            st.error(f"Could not load the route ({type(e).__name__}). Check the internet, "
                     "or tick Demo mode to use a saved route.")

# ---------------- Main screen ----------------
st.title("🏁 EV Pit Wall")
st.caption("Plan charging like a pit stop, and see the risk.")

if "base" not in st.session_state:
    st.info("Set your route on the left and press **Plan trip**.")
    st.stop()

trip = st.session_state.trip
base = st.session_state.base
best = base["best"]

if st.session_state.get("message"):
    st.warning(st.session_state.message)

source = "Open Charge Map" if trip["charger_source"] == "live" else "backup list"
road = "flat (elevation unavailable)" if trip.get("flat_road") else "with hills"
st.caption(f"{trip['from']} → {trip['to']} · {trip['km']:.0f} km {road} · "
           f"{trip['temp']:.0f} °C · {len(trip['chargers'])} fast chargers on route ({source})")

# Headline numbers
if best is None:
    st.error("No strategy keeps the battery above 10% on this route. Try more starting charge or a slower speed.")
else:
    r = best["risk"]
    c1, c2, c3 = st.columns(3)
    c1.metric("Typical trip time", fmt_hours(r["typical"]))
    c2.metric("Battery stays above 10%", fmt_pct(r['p_safe']))
    c2.progress(r["p_safe"])
    c3.metric("Likely time range", f"{fmt_hours(r['fast'])} – {fmt_hours(r['slow'])}")

# Map
m = folium.Map(location=trip["points"][len(trip["points"]) // 2], zoom_start=8, tiles="OpenStreetMap")
folium.PolyLine(trip["points"], color="#e10600", weight=5).add_to(m)
folium.Marker(trip["start"], tooltip="Start: " + trip["from"], icon=folium.Icon(color="blue", icon="play")).add_to(m)
folium.Marker(trip["end"], tooltip="Finish: " + trip["to"], icon=folium.Icon(color="black", icon="flag")).add_to(m)
pit_spots = {(s["lat"], s["lon"]) for s in best["stops"]} if best else set()  # names can repeat
for c in trip["chargers"]:
    label = f"{c['name']} · {c['kw']:.0f} kW · km {c['at_km']:.0f}"
    if (c["lat"], c["lon"]) in pit_spots:
        folium.Marker([c["lat"], c["lon"]], tooltip="PIT STOP: " + label,
                      icon=folium.Icon(color="green", icon="flash")).add_to(m)
    else:
        folium.CircleMarker([c["lat"], c["lon"]], radius=5, color="gray", fill=True, tooltip=label).add_to(m)
st_folium(m, height=420, use_container_width=True, returned_objects=[])

# Strategy cards
st.subheader("Strategies")
if base["plans"]:
    cols = st.columns(len(base["plans"]))
    for col, plan in zip(cols, base["plans"]):
        with col.container(border=True):
            tag = " ✅ RECOMMENDED" if plan["recommended"] else ""
            st.markdown(f"**{plan['name']}**{tag}")
            st.caption(f"{plan['stop_count']} stop(s): {describe_stops(plan)}")
            st.write(f"Typical: **{fmt_hours(plan['risk']['typical'])}**")
            st.write(f"Battery stays above 10%: **{fmt_pct(plan['risk']['p_safe'])}**")
            st.write(f"Arrive with: {plan['result']['arrival_soc'] * 100:.0f}%")
for note in base["skipped"]:
    st.caption("✖ " + note)

st.subheader("Why this plan")
st.info(explain_plan(best, base["plans"]))

# Battery "tyre wear" chart
if base["plans"]:
    st.subheader("Battery \"tyre wear\"")
    rows = []
    for plan in base["plans"]:
        for km, soc in plan["result"]["profile"]:
            rows.append({"km": km, "battery %": soc * 100, "strategy": plan["name"]})
    st.line_chart(pd.DataFrame(rows), x="km", y="battery %", color="strategy")

# Team radio
st.subheader("📻 Team radio")
st.caption("Ask a what-if. The base plan stays the same; each answer is compared with it. " + HELP)
for role, text in st.session_state.chat:
    st.chat_message(role).markdown(text)

question = st.chat_input("e.g. What if I drive 10 km/h faster?")
if question:
    new_params, changes = parse_whatif(question, base["params"])
    if not changes:
        answer = "Sorry, I didn't catch that. " + HELP
    else:
        new = plan_trip(trip, new_params)
        answer = f"If you {', '.join(changes)}: {compare(best, new['best'])}"
        if new["best"]:
            answer += f"\n\nBest plan then: **{new['best']['name']}**, {describe_stops(new['best'])}."
            if new["best"]["risk"]["p_safe"] < 0.90:
                answer += "\n\n⚠️ Box, box: no strategy reaches 90% confidence with that change."
    st.session_state.chat += [("user", question), ("assistant", answer)]
    st.rerun()

st.divider()
st.caption("Honest note: the energy model is simplified, and the random variation used in the risk check "
           "(energy ±8%, speed ±5%, temperature ±2 °C, 30% chance of a ~10 min queue) is an assumption, "
           "not measured data.")

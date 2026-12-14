---
title: EV Pit Wall
emoji: 🏁
colorFrom: red
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
short_description: Plan EV charging like an F1 pit stop, and see the risk.
---

# EV Pit Wall

Plan an electric-car road trip like an F1 pit strategy: compare 0, 1 and 2 charging stops,
see how likely the battery stays above 10%, and ask "what if" questions on the Team radio.

Run locally: `streamlit run asgi_app.py`

Data: OSRM (route), Open-Meteo (places, weather, elevation), Open Charge Map (chargers, CC BY 4.0,
needs a free key in the `OCM_KEY` secret). Map tiles: Esri and OpenStreetMap.
3D cars: Kenney Car Kit (CC0).

Honest note: the energy model is simplified, and the random variation in the risk check is an assumption.

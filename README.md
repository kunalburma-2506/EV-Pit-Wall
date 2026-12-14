# EV Pit Wall

Plan an electric-car road trip like an F1 pit strategy: compare 0, 1 and 2 charging stops,
see how likely the battery stays above 10%, and ask "what if" questions on the Team radio.

Run locally: `streamlit run asgi_app.py`

Data: OSRM (route), Open-Meteo (places, weather, elevation), Open Charge Map (chargers, CC BY 4.0,
needs a free key in the `OCM_KEY` environment variable). Map tiles: Esri and OpenStreetMap.
3D cars: Kenney Car Kit (CC0).

Honest note: the energy model is simplified, and the random variation in the risk check is an assumption.

Hosting: Render (free web service, Docker). `render.yaml` describes the service; set `OCM_KEY` in Render.

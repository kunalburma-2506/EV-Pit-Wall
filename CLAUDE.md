PROJECT: "EV Pit Wall", an F1-style EV road-trip planner for my first 24-hour hackathon.
I'm a first-semester student and a beginner, so keep code simple, explain changes in plain words, and ASK ME whenever you're blocked or a choice is mine (route, car, API keys, deadlines).

IDEA
A charging stop is a pit stop. The app plans an EV trip like an F1 pit strategy, shows the risk, and has a "Team radio" chat for what-if questions.
Pitch line: "Plan charging like a pit stop, and see the risk."

STACK (all free): Python 3.10+, Streamlit, requests, numpy, folium + streamlit-folium.
Data: OSRM demo server (route), Open-Meteo (place search, temperature, elevation), Open Charge Map (chargers, free key in env var OCM_KEY).
Optional later: Claude API only to turn what-if text into parameters (never to do the maths).

FILES
- route.py: geocode(name); get_route(start, end) via OSRM -> km, hours, points; build_segments(points, route_km) -> ~60 segments with km, slope (elevation change), end_km, lat, lon. If the elevation call fails, treat the road as flat.
- chargers.py: get_temperature (fallback 25 C); find_route_chargers (check every 40 km, keep the fastest charger of 25 kW or more); get_chargers uses live data if OCM_KEY works, otherwise data/chargers_backup.json (name, at_km, kw, lat, lon).
- model.py: CARS dict (battery_kwh 40, base_kwh_km 0.16 at 80 km/h and 22 C, mass_kg 1500, max_dc_kw 50) and kwh_per_km(speed, temp, slope, car). Drag factor 0.4 + 0.6*(speed/80)^2. Climate factor 1 + 0.01*max(0, 22 - temp) + 0.008*max(0, temp - 28). Hill energy = mass*9.81*slope*1000/3.6e6 kWh per km, and downhill recovers 60%.
- planner.py: simulate_trip drives the segments, charges to 80% at stops (power = min(charger kW, car max) * 0.75, plus 5 minutes overhead and any queue), and returns hours, lowest battery level, arrival level. make_plans tries 0, 1 and 2 stops (2-stop pairs at least 40 km apart), drops plans whose lowest level is under 10%, and keeps the fastest of each stop count as Strategy A, B and C.
- risk.py: run_risk does 1,000 runs with fixed seed 42. Energy x N(1, 0.08), speed x N(1, 0.05), temperature + N(0, 2), 30% chance of a charger queue (exponential, mean 10 min). It returns p_safe (share of runs where the battery stays at 10% or more), fast/typical/slow (10th percentile, median, 90th percentile hours), and has fmt_hours.
- engine.py: DEFAULT_PARAMS (car, start_soc 0.9, speed 90, queue_min 0, temp_shift 0); load_trip (internet part); load_trip_cached (demo mode, saves data/trip_<from>_<to>.json); plan_trip (pure maths); pick_best = fastest plan with p_safe of 0.90 or more, else the highest p_safe.
- whatif.py: parse_whatif (keyword/regex: "10 km/h faster", "start at 70%", "20 minute queue", "8 degrees colder"), clamp, compare(old_best, new_best) -> "You would arrive about X min sooner/later, and confidence goes from A% to B%", explain_plan -> the "Why this plan" text.
- app.py (Streamlit): sidebar with From, To, starting battery, cruise speed, a Demo mode checkbox and a Plan trip button. Main screen shows a folium map (route, start/finish, green pit-stop markers), the typical time, "Battery stays above 10%" with a progress bar, the likely time range, strategy cards (recommended one tagged), "Why this plan", and a "Team radio" chat that compares each what-if against the base plan without changing it.
- Tests that run offline: test_offline.py (synthetic route) and test_mocked.py (fake internet responses). Run them after every change.

PLAN (24 hours)
0-4h setup; 4-12h engine; 12-18h app screen; 18-21h what-if chat; 21-24h polish, README, backup demo video, pitch. If behind, cut in this order: AI question reader, battery line chart, 2-stop plans, then the chat. Never cut the map, the confidence percentage or the strategy cards.

KNOWN STATE
(Updated 2026-12-14.) All files were built from this spec. Both test files pass. The app was tested live in the browser: OSRM, Open-Meteo and Open Charge Map all work, and Team radio and Demo mode work. Demo route is now Delhi to Chandigarh (259 km): Strategy B (1 stop) is faster but about 87% safe, so the app recommends Strategy C (2 stops, about 94%). Delhi to Jaipur (303 km) only gives one safe plan with the 40 kWh car. Strategy letters are fixed: A = 0 stops, B = 1, C = 2. data/chargers_backup.json now holds 17 REAL chargers from Open Charge Map (CC BY 4.0) for 6 routes, and data/trip_*.json are the saved routes for Demo mode. The folium map still needs internet for map tiles.
Later the same day: the 3D car uses Kenney Car Kit models (CC0) in static/models (served via enableStaticServing). The map (trip_map.py) uses Esri dark tiles (no key; CARTO now needs a key), colours the route by battery level and shows every charger near the road (trip['all_chargers']) plus a race timeline table. load_trip runs its calls in parallel (about 5 s live instead of 13 s) and the app caches results. A live run no longer overwrites a saved demo file. Start the site with `streamlit run asgi_app.py`: it adds /sw.js and /offline.html so visitors with no internet see an offline page. Hosting choice: Render.com free web service (Docker, render.yaml blueprint, OCM_KEY set in Render). Hugging Face was dropped: Docker Spaces now need a paid PRO plan.
Later again: the planner checks up to 3 roads (OSRM alternatives) and any number of stops (dynamic programming, every stop to 80%); strategies are 'fastest' and 'extra buffer' per road, and a road with too few chargers is left out with a plain explanation (longest gap vs one-charge range) instead of a negative battery. forecast.py adds the Trip forecast (range, energy, checkpoints table). traffic.py uses TomTom (env var TOMTOM_KEY, optional) for delay and slower speeds (+10% stop-go energy is an assumption). radio.py answers Team radio with Claude (claude-opus-5-5, env var ANTHROPIC_API_KEY, optional): Claude only explains, every what-if runs our planner through a tool; without the key the keyword radio stays. car3d.py shows a real lookalike model from static/models/real/<name>.glb (Sketchfab, CC BY, credits in model.py) when the file is there, else the Kenney stand-in. Not yet checked live: TomTom and Claude (no keys set yet).

YOUR TASKS
1. Create the venv, install requirements, run both tests.
2. Run streamlit run app.py, press Plan trip, and fix errors from the live services (keep the existing fallbacks).
3. Ask me for my Open Charge Map key (env var only, never in files or git).
4. Ask me for my demo route and help me collect real chargers.
5. Make demo mode work so the demo survives bad wifi.
6. If time remains: a battery "tyre wear" line chart (add a profile list to simulate_trip), a README with screenshots, and a 3-4 minute pitch script.

RULES
Keep this structure and framework. The simulation does all the maths. State honestly that the energy model is simplified and the variation numbers are assumptions. Commit to git often, with venv/ and .env ignored.

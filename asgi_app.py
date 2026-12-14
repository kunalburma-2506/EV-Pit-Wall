"""asgi_app.py - starts the website. Run: streamlit run asgi_app.py

It runs the normal app (app.py) and adds two small web addresses for the offline page:
- /offline.html  the page people see when they have no internet
- /sw.js         the service worker that saves that page in the browser
"""
import os

import streamlit as st
from starlette.responses import FileResponse
from starlette.routing import Route

HERE = os.path.dirname(os.path.abspath(__file__))
OFFLINE_DIR = os.path.join(HERE, "offline")


async def offline_page(request):
    return FileResponse(os.path.join(OFFLINE_DIR, "offline.html"), media_type="text/html")


async def service_worker(request):
    # no-cache: browsers always check for a newer service worker.
    return FileResponse(os.path.join(OFFLINE_DIR, "sw.js"), media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


app = st.App(
    os.path.join(HERE, "app.py"),
    routes=[Route("/offline.html", offline_page), Route("/sw.js", service_worker)],
)

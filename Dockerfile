# Dockerfile - how the host (Render) builds and runs the website.
FROM python:3.14-slim

# Run the app as a normal user, not as root (safer).
RUN useradd -m -u 1000 user
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user . .
USER user

# The host tells the app which port to use in $PORT (Render: 10000). 7860 if it doesn't.
EXPOSE 7860
CMD ["sh", "-c", "streamlit run asgi_app.py --server.port ${PORT:-7860} --server.address 0.0.0.0 --server.headless true"]

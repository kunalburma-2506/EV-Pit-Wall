# Dockerfile - how Hugging Face Spaces builds and runs the website.
FROM python:3.14-slim

# Hugging Face runs the app as a normal user (id 1000), not as root.
RUN useradd -m -u 1000 user
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user . .
USER user

# Hugging Face sends visitors to port 7860.
EXPOSE 7860
CMD ["streamlit", "run", "asgi_app.py", "--server.port", "7860", "--server.address", "0.0.0.0", "--server.headless", "true"]

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 openssl && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir paho-mqtt==2.1.0
WORKDIR /app
COPY src ./src
COPY red ./red
# Certificado de laboratorio para el HTTPS de la Nube; no usar fuera del montaje.
RUN openssl req -x509 -newkey rsa:2048 -nodes -days 365 -keyout /app/clave.pem -out /app/cert.pem \
    -subj "/CN=nube" -addext "subjectAltName=DNS:nube"

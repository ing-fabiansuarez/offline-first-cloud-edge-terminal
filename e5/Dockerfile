# Imagen de E5: PyTorch solo CPU (no se asume GPU, como en el equipo de referencia del diagnóstico).
# Construir desde la raíz de codigo_evaluacion:  docker build -f e5/Dockerfile -t evaluacion-e5 .
FROM python:3.12-slim
RUN pip install --no-cache-dir numpy==2.1.3 \
 && pip install --no-cache-dir torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu
WORKDIR /app
COPY e5 ./e5

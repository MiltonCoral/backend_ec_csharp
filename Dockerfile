# Usa una imagen base de Python
FROM python:3.11-slim

# Establece el directorio de trabajo dentro del contenedor
WORKDIR /usr/src/app

# Instala dependencias
RUN apt-get update && apt-get install -y \
    postgresql-client \
    libglib2.0-0 \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libpangocairo-1.0-0 \
    libcairo2 \
    libgdk-pixbuf-2.0-0 \
    libffi-dev \
    shared-mime-info \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copia el resto de tu código
COPY . .

# Expone el puerto por defecto de Django
EXPOSE 8000

# Production CMD: collect static files then start Gunicorn.
# Dev docker-compose overrides this with runserver via the `command:` key.
# Workers: 3 is appropriate for a 2-core container (2*CPU+1 guideline).
# Timeout: 120s accommodates PDF generation and SRI XML signing.
# Logs: - routes both access and error logs to stdout/stderr for Docker log collection.
CMD ["sh", "-c", "python manage.py collectstatic --noinput && gunicorn core.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 120 --log-level info --access-logfile - --error-logfile -"]
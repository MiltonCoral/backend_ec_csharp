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

# Comando por defecto para correr el servidor de desarrollo
# Nota: La opción 0.0.0.0 es crucial para que sea accesible desde Windows
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
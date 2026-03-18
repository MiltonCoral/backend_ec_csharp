# Usa una imagen base de Python
FROM python:3.11-slim

# Establece el directorio de trabajo dentro del contenedor
WORKDIR /usr/src/app

# Instala dependencias
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copia el resto de tu código
COPY . .

# Expone el puerto por defecto de Django
EXPOSE 8000

# Comando por defecto para correr el servidor de desarrollo
# Nota: La opción 0.0.0.0 es crucial para que sea accesible desde Windows
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
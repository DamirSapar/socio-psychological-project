# Используем стабильный и легкий образ
FROM python:3.11-slim

# Устанавливаем рабочую директорию
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Копируем бинарник uv прямо из официального Docker-образа
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Копируем файлы зависимостей
# Если у тебя uv.lock и pyproject.toml, копируй их. Если пока просто requirements.txt — оставляем его.
COPY requirements.txt .

# Устанавливаем зависимости системы через uv (флаг --system говорит uv ставить пакеты в глобальный python контейнера)
RUN uv pip install --system --no-cache -r requirements.txt

# Копируем остальной код проекта
COPY . .

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
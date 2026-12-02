FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install -r /app/backend/requirements.txt

COPY . /app

# Run as an unprivileged user. It can create files in /app (the default SQLite
# database when QA_TOOL_DATABASE_URL is not set) but not change the code.
RUN useradd --system --no-create-home qatool && chown qatool /app
USER qatool

EXPOSE 8000

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]

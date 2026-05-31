FROM python:3.12-slim

WORKDIR /app

ENV HOST=0.0.0.0
ENV PORT=8765
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY app.py README.md example_prompts.json ./
RUN mkdir -p design_data

EXPOSE 8765

CMD ["python", "app.py"]

FROM python:3.12-slim

RUN useradd -m -u 1000 appuser

WORKDIR /app

ENV HF_HOME="/app/.cache/huggingface"
ENV MODEL_NAME="intfloat/multilingual-e5-small"

RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN mkdir -p /app/.cache/huggingface && \
    python -c "import os; from sentence_transformers import SentenceTransformer as S; S(os.environ['MODEL_NAME'])"

COPY main.py .

RUN chown -R 1000:1000 /app /home/appuser

ENV HF_HUB_OFFLINE=1
ENV TRANSFORMERS_OFFLINE=1

USER 1000

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]

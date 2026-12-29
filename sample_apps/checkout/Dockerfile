FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY checkout_app ./checkout_app
COPY load.py .
# ROLE (checkout | inventory) picks which service this container runs; see checkout_app/config.py.
# Uvicorn's access log is off: requests are recorded as spans, metrics and JSON logs instead.
CMD ["uvicorn", "checkout_app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

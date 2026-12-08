# Agry-Key DL Price Forecasting Microservice

A FastAPI microservice for agricultural commodity price trend forecasting.

## Run Locally

From the repository root, install the service dependencies and start the API:

```bash
cd dl_microservice
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 7860
```

When running the full repository with Docker Compose:

```bash
cd ..
docker compose up -d --build dl_microservice
```

The service is then available at `http://localhost:7860`.

## API Endpoint

### `POST /api/predict`

The endpoint uses bearer-token authentication.

```bash
curl -X POST http://localhost:7860/api/predict \
  -H "Authorization: Bearer <DL_SERVICE_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"district":"Palakkad","commodity":"Paddy"}'
```

Example request body:

```json
{
  "district": "Palakkad",
  "commodity": "Paddy"
}
```

Example response shape (values are illustrative):

```json
{
  "commodity": "Paddy",
  "predicted_trend_30_days": "UP",
  "confidence_score": 0.92
}
```

Response fields and model behavior may evolve. Consult the service's interactive API documentation if available.

## Configuration

Set `DL_SERVICE_TOKEN` through environment variables or deployment secrets, and configure the backend to use the same token when calling this service. Do not commit tokens to source control.

## Docker

From the repository root:

```bash
docker compose up -d --build
```

## Documentation

For repository setup and deployment, see the [root README](../README.md).

# 🚀 API Quick Start Guide

## What Was Created

A **FastAPI REST API** that wraps your Sentinel-2 pipeline. Instead of manually running Python scripts, you now have HTTP endpoints to:

1. **Submit** parcel data via POST request
2. **Check** job status via GET request  
3. **Download** results (CSV, JSON, NPY files) via GET request

## Installation (One-time)

```bash
# Install API packages
pip install fastapi uvicorn pydantic requests

# Or use the requirements file
pip install -r requirements-api.txt
```

## Start the Server

```bash
python api.py
```

You'll see:
```
🚀 Sentinel-2 Processing API
API Docs: http://localhost:8000/docs
ReDoc: http://localhost:8000/redoc
Starting server on http://0.0.0.0:8000/
```

## Use the API (3 Steps)

### Step 1: Submit Processing Job

```bash
curl -X POST "http://localhost:8000/process" \
  -H "Content-Type: application/json" \
  -d '{
    "parcels": [{
      "id": "P1",
      "name": "Parcelle_1",
      "area_ha": 5.0,
      "coordinates": [
        {"lat": 43.5, "lng": 3.5},
        {"lat": 43.505, "lng": 3.5},
        {"lat": 43.505, "lng": 3.505},
        {"lat": 43.5, "lng": 3.505}
      ]
    }]
  }'
```

**Response:**
```json
{
  "job_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "check_url": "/status/550e8400-e29b-41d4-a716-446655440000"
}
```

Copy the `job_id` for the next step.

### Step 2: Check Status (Repeat Until Done)

```bash
curl "http://localhost:8000/status/550e8400-e29b-41d4-a716-446655440000"
```

**Response while processing:**
```json
{"job_id": "550e8400...", "status": "processing", ...}
```

**Response when done:**
```json
{"job_id": "550e8400...", "status": "completed", "results": {...}}
```

### Step 3: Download Results

```bash
# Get list of files
curl "http://localhost:8000/results/550e8400-e29b-41d4-a716-446655440000"

# Download a specific file
curl "http://localhost:8000/download/550e8400-e29b-41d4-a716-446655440000/Parcelle_1_S2_L2A_2024_stats.json" \
  -o stats.json
```

## Use Python Client (Easier)

```bash
python api_client.py
```

This runs the full test flow automatically.

## API Endpoints Summary

| Method | Endpoint | Purpose |
|--------|----------|---------|
| POST | `/process` | Submit parcels for processing |
| GET | `/status/{job_id}` | Check job status |
| GET | `/results/{job_id}` | Get detailed results |
| GET | `/download/{job_id}/{filename}` | Download a result file |
| GET | `/jobs` | List all jobs |
| GET | `/docs` | Interactive API docs (Swagger) |

## What Happens Inside

1. Your parcel JSON is saved to `test.json`
2. `convert.py` downloads Sentinel-2 data for each parcel → `sentinel2_output/*.tif`
3. `extract.py` processes each `.tif` file → `extraction_output/*.csv`, `*.json`, `*.npy`
4. Results are returned to you

## Example: Python Integration

```python
import requests
import time

# Submit
job = requests.post("http://localhost:8000/process", json={
    "parcels": [{
        "id": "P1", "name": "Parcel", "area_ha": 5.0,
        "coordinates": [
            {"lat": 43.5, "lng": 3.5},
            {"lat": 43.51, "lng": 3.5},
            {"lat": 43.51, "lng": 3.51},
            {"lat": 43.5, "lng": 3.51}
        ]
    }]
}).json()

job_id = job["job_id"]

# Wait
while requests.get(f"http://localhost:8000/status/{job_id}").json()["status"] != "completed":
    time.sleep(5)

# Download
result = requests.get(f"http://localhost:8000/download/{job_id}/Parcel_S2_L2A_2024_stats.json")
with open("stats.json", "wb") as f:
    f.write(result.content)
```

## Files Created

- **api.py** - Main FastAPI application (run this)
- **api_client.py** - Test client script
- **requirements-api.txt** - Dependencies for the API
- **API_README.md** - Full documentation

## Features

✅ Async processing (submit and check status later)
✅ Multiple parcels in one request
✅ Direct file downloads
✅ Auto-generated docs at `/docs`
✅ Error handling & job history
✅ No authentication needed (local use)

## Next Steps

1. Start the server: `python api.py`
2. Open browser: http://localhost:8000/docs
3. Use the interactive Swagger UI to test endpoints
4. Or use `python api_client.py` to run a full example
5. Or use `curl` commands above

---

**That's it!** You now have a full REST API for your Sentinel-2 pipeline. 🎉

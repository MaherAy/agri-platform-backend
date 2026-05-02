# 🛰️ Sentinel-2 Processing API

A FastAPI-based REST API for processing satellite imagery using the Sentinel-2 pipeline. This API wraps `convert.py` and `extract.py` to provide a simple HTTP interface for downloading and analyzing Sentinel-2 data.

## 📋 Features

- **RESTful HTTP API** - Standard POST/GET endpoints for easy integration
- **Asynchronous Processing** - Submit jobs and check status without blocking
- **Parcel-based Processing** - Process multiple agricultural parcels in one request
- **Comprehensive Results** - Returns CSV, JSON statistics, and NumPy arrays
- **File Download** - Direct download of processed results
- **Auto-documentation** - Swagger UI and ReDoc available at `/docs`

## 🚀 Quick Start

### Installation

```bash
# Install API dependencies
pip install -r requirements-api.txt

# OR install all dependencies (includes convert.py, extract.py)
pip install -r requirements.txt -r requirements-api.txt
```

### Start the API Server

```bash
python api.py
```

Output:
```
🚀 Sentinel-2 Processing API
======================================================================

API Docs: http://localhost:8000/docs
ReDoc: http://localhost:8000/redoc

Starting server on http://0.0.0.0:8000/
```

### Test the API

```bash
python api_client.py
```

Or manually with curl:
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

## 📡 API Endpoints

### 1. **POST /process** - Submit Processing Job

Submit parcel data for Sentinel-2 processing.

**Request:**
```json
{
  "parcels": [
    {
      "id": "P1",
      "name": "Parcelle_1",
      "area_ha": 5.0,
      "coordinates": [
        {"lat": 43.5, "lng": 3.5},
        {"lat": 43.505, "lng": 3.5},
        {"lat": 43.505, "lng": 3.505},
        {"lat": 43.5, "lng": 3.505}
      ]
    }
  ]
}
```

**Response:**
```json
{
  "job_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "Processing started. Use GET /status/{job_id} to check progress",
  "check_url": "/status/550e8400-e29b-41d4-a716-446655440000"
}
```

---

### 2. **GET /status/{job_id}** - Check Job Status

Get the current status of a processing job.

**Response (Processing):**
```json
{
  "job_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "processing",
  "created_at": "2024-05-02T10:30:00.000000",
  "started_at": "2024-05-02T10:30:05.000000",
  "completed_at": null,
  "error": null,
  "results": null
}
```

**Response (Completed):**
```json
{
  "job_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "completed",
  "created_at": "2024-05-02T10:30:00.000000",
  "started_at": "2024-05-02T10:30:05.000000",
  "completed_at": "2024-05-02T11:45:30.000000",
  "error": null,
  "results": {
    "csv_files": [...],
    "json_files": [...],
    "npy_files": [...],
    "summary": {...}
  }
}
```

---

### 3. **GET /results/{job_id}** - Get Detailed Results

Retrieve the full results of a completed job.

**Response:**
```json
{
  "job_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "completed",
  "created_at": "2024-05-02T10:30:00.000000",
  "completed_at": "2024-05-02T11:45:30.000000",
  "results": {
    "csv_files": [
      {
        "filename": "Parcelle_1_S2_L2A_2024_pixels.csv",
        "path": "extraction_output/Parcelle_1_S2_L2A_2024_pixels.csv",
        "size_bytes": 1524690
      }
    ],
    "json_files": [
      {
        "filename": "Parcelle_1_S2_L2A_2024_stats.json",
        "path": "extraction_output/Parcelle_1_S2_L2A_2024_stats.json",
        "size_bytes": 2845
      }
    ],
    "npy_files": [
      {
        "filename": "Parcelle_1_S2_L2A_2024_arrays.npy",
        "path": "extraction_output/Parcelle_1_S2_L2A_2024_arrays.npy",
        "size_bytes": 3456789
      }
    ],
    "summary": {
      "total_csv": 1,
      "total_json": 1,
      "total_npy": 1,
      "output_directory": "/path/to/extraction_output"
    }
  }
}
```

---

### 4. **GET /download/{job_id}/{filename}** - Download Result File

Download a result file as binary data.

**Example:**
```bash
curl -X GET "http://localhost:8000/download/550e8400-e29b-41d4-a716-446655440000/Parcelle_1_S2_L2A_2024_stats.json" \
  -o my_stats.json
```

---

### 5. **GET /jobs** - List All Jobs

Get a list of all submitted jobs and their status.

**Response:**
```json
{
  "total_jobs": 2,
  "jobs": [
    {
      "job_id": "550e8400-e29b-41d4-a716-446655440000",
      "status": "completed",
      "created_at": "2024-05-02T10:30:00.000000"
    },
    {
      "job_id": "660e8400-e29b-41d4-a716-446655440001",
      "status": "processing",
      "created_at": "2024-05-02T10:45:00.000000"
    }
  ]
}
```

---

### 6. **GET /** - API Info

Get API information and available endpoints.

## 🔄 Workflow

```
Client                          API Server                  Pipeline
|                               |                              |
|--- POST /process ------------->|                              |
|   (parcel JSON)               |                              |
|                               |--- Save JSON to test.json --->|
|                               |                              |
|<-- job_id + pending ----------|                              |
|                               |                              |
|--- GET /status/{job_id} ----->|                              |
|                               |                              |
|<-- status: processing --------|--- Run convert.py ---------->|
|                               |  (Download Sentinel-2 data)   |
|                               |                              |
|                               |--- Run extract.py ---------->|
|                               | (Process .tif files)        |
|                               |                              |
|<-- status: completed ---------|                              |
|                               |                              |
|--- GET /results/{job_id} ---->|                              |
|                               |                              |
|<-- All results metadata ------|                              |
|                               |                              |
|--- GET /download/.../file.csv>|                              |
|                               |                              |
|<-- File binary data -----------|                              |
```

## 📊 Result Files

For each parcel processed, you get three types of output files:

### 1. **CSV Files** (`*_pixels.csv`)
Contains pixel-level data with one row per valid pixel:
```csv
row,col,x_m,y_m,B02,B03,B04,B08,B11,NDVI
0,0,500000.0,4800000.0,0.0456,0.0512,0.0389,0.2134,0.1456,0.3462
1,0,500010.0,4800000.0,0.0467,0.0523,0.0401,0.2145,0.1467,0.3512
...
```

### 2. **JSON Files** (`*_stats.json`)
Contains metadata and statistical summaries:
```json
{
  "meta": {
    "fichier": "Parcelle_1_S2_L2A_2024.tif",
    "bandes": ["B02", "B03", "B04", "B08", "B11"],
    "resolution": [10.0, 10.0],
    "dimensions": {"width": 256, "height": 256},
    "crs": "EPSG:32631",
    "nodata": 0
  },
  "statistiques": {
    "B02": {
      "pixels_valides": 65536,
      "min": 0.0,
      "max": 0.5,
      "mean": 0.145,
      "std": 0.067,
      "median": 0.142,
      "p25": 0.089,
      "p75": 0.201
    },
    "NDVI": {
      "pixels_valides": 65536,
      "min": -0.2,
      "max": 0.8,
      "mean": 0.42,
      "std": 0.18,
      "median": 0.45,
      "p25": 0.28,
      "p75": 0.58
    }
  }
}
```

### 3. **NPY Files** (`*_arrays.npy`)
NumPy arrays containing raw data (bands, data arrays, NDVI) for Python analysis:
```python
import numpy as np

data = np.load("Parcelle_1_S2_L2A_2024_arrays.npy", allow_pickle=True).item()
print(data.keys())  # dict_keys(['bands', 'data', 'ndvi'])
print(data['bands'])  # ['B02', 'B03', 'B04', 'B08', 'B11']
print(data['data'].shape)  # (5, 256, 256) - 5 bands, 256x256 pixels
print(data['ndvi'].shape)  # (256, 256)
```

## 🔐 Authentication

Currently, the API is **unsecured** for local development. For production deployment, consider adding:

- API Key authentication
- JWT tokens
- Rate limiting
- CORS settings
- HTTPS/TLS

## 📈 Performance

### Processing Time
- **Convert** (download Sentinel-2): 5-30 minutes per parcel (depends on cloud cover, parcel size)
- **Extract** (process .tif files): 1-5 minutes per parcel
- **Total**: 6-35 minutes per parcel

### Tips
- Submit multiple parcels in one request to parallelize downloads
- Check status periodically (don't hammer the endpoint)
- Download results immediately after completion (temporary job files may be cleaned up)

## 🛠️ Development

### Project Structure
```
api/
├── api.py                      # FastAPI application
├── api_client.py               # Test client script
├── convert.py                  # Sentinel-2 download (openEO)
├── extract.py                  # Data extraction (rasterio)
├── pipeline.py                 # Orchestration script
├── requirements.txt            # Pipeline dependencies
├── requirements-api.txt        # API dependencies
├── test.json                   # Input parcel data
├── sentinel2_output/           # Downloaded .tif files
└── extraction_output/          # Results (CSV, JSON, NPY)
```

### Modify API Behavior

Edit [api.py](api.py):
- Change `HOST` and `PORT` in the `__main__` section
- Modify timeout in `run_pipeline()` function
- Add authentication middleware
- Change job storage backend (currently in-memory)

## 📝 Example: Full Integration

```python
import requests
import time

# 1. Submit job
response = requests.post("http://localhost:8000/process", json={
    "parcels": [{
        "id": "P1",
        "name": "My Parcel",
        "area_ha": 10.0,
        "coordinates": [
            {"lat": 43.5, "lng": 3.5},
            {"lat": 43.51, "lng": 3.5},
            {"lat": 43.51, "lng": 3.51},
            {"lat": 43.5, "lng": 3.51}
        ]
    }]
})
job_id = response.json()["job_id"]
print(f"Job submitted: {job_id}")

# 2. Poll for completion
while True:
    status = requests.get(f"http://localhost:8000/status/{job_id}").json()
    if status["status"] == "completed":
        break
    print(f"Status: {status['status']}")
    time.sleep(10)

# 3. Get results
results = requests.get(f"http://localhost:8000/results/{job_id}").json()
print(f"Generated {results['results']['summary']['total_csv']} CSV files")

# 4. Download a file
file_response = requests.get(
    f"http://localhost:8000/download/{job_id}/My_Parcel_S2_L2A_2024_stats.json"
)
with open("stats.json", "wb") as f:
    f.write(file_response.content)
```

## 🐛 Troubleshooting

### "Cannot connect to API"
- Make sure `python api.py` is running
- Check the port (default: 8000)
- Verify with `curl http://localhost:8000/`

### "Job failed: convert.py failed"
- Ensure openEO credentials are cached
- Run `python convert.py` manually to test authentication
- Check internet connection

### "No .tif files found"
- convert.py may not have completed
- Check `sentinel2_output/` directory
- Verify parcel coordinates are valid (not over ocean/clouds)

### "Files not found for download"
- Job may not be completed yet
- extraction_output/ files may have been cleaned up
- Check job status before downloading

## 📚 References

- [openEO Documentation](https://openeo.org)
- [Copernicus Data Space](https://dataspace.copernicus.eu/)
- [Sentinel-2 Bands](https://en.wikipedia.org/wiki/Sentinel-2)
- [FastAPI Docs](https://fastapi.tiangolo.com/)

## 📄 License

Same as parent project

---

**API Version**: 1.0.0
**Last Updated**: May 2, 2026

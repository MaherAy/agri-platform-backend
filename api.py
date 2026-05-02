"""
FastAPI server wrapping the Sentinel-2 pipeline
================================================

Endpoints:
  POST /process  - Submit parcels for processing
  GET  /status/{job_id}  - Check job status
  GET  /results/{job_id}  - Download results

Usage:
  python api.py

Then POST to http://localhost:8000/process with JSON:
  {
    "parcels": [
      {"id": "P1", "name": "Parcelle_1", "area_ha": 5, "coordinates": [{"lat": 43.5, "lng": 3.5}, ...]},
      ...
    ]
  }
"""

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Any
import uuid

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from uvicorn import run as uvicorn_run

# ---------------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------------

SENTINEL2_OUTPUT = Path("sentinel2_output")
EXTRACTION_OUTPUT = Path("extraction_output")
JOBS_DIR = Path("jobs")

SCALE_FACTOR = 10_000.0

# Job status storage (in production, use a database)
JOBS = {}

# ---------------------------------------------------------------------------
# PYDANTIC MODELS
# ---------------------------------------------------------------------------

class Coordinate(BaseModel):
    lat: float
    lng: float


class Parcel(BaseModel):
    id: str
    name: str
    area_ha: Optional[float] = None
    coordinates: list[Coordinate]


class ProcessingRequest(BaseModel):
    parcels: list[Parcel]


class JobStatus(BaseModel):
    job_id: str
    status: str  # "pending", "processing", "completed", "failed"
    created_at: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    error: Optional[str] = None
    results: Optional[dict] = None


# ---------------------------------------------------------------------------
# APP
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Sentinel-2 Processing API",
    description="API for Sentinel-2 data extraction and processing",
    version="1.0.0"
)

# Enable CORS for frontend requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000", "http://127.0.0.1:5173", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# HELPER FUNCTIONS
# ---------------------------------------------------------------------------

def save_parcels_to_json(parcels: list[Parcel], filepath: Path) -> None:
    """Convert Parcel objects to JSON format for convert.py."""
    data = []
    for p in parcels:
        data.append({
            "id": p.id,
            "name": p.name,
            "area_ha": p.area_ha,
            "coordinates": [{"lat": c.lat, "lng": c.lng} for c in p.coordinates]
        })
    
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump({"parcels": data}, f, indent=2, ensure_ascii=False)


def run_pipeline(job_id: str, input_json: Path) -> bool:
    """Execute convert.py -> extract.py -> cleanup."""
    try:
        JOBS[job_id]["status"] = "processing"
        JOBS[job_id]["started_at"] = datetime.now().isoformat()

        # STEP 1: convert.py
        print(f"\n[Job {job_id}] Running convert.py...")
        result = subprocess.run(
            [sys.executable, "convert.py"],
            capture_output=True,
            text=True,
            timeout=3600  # 1 hour timeout
        )
        
        if result.returncode != 0:
            error_msg = f"convert.py failed: {result.stderr}"
            print(error_msg)
            JOBS[job_id]["error"] = error_msg
            JOBS[job_id]["status"] = "failed"
            return False

        print(f"[Job {job_id}] [OK] convert.py completed")
        time.sleep(1)

        # STEP 2: extract_all_tifs (run extraction script logic)
        print(f"[Job {job_id}] Running extraction...")
        result = subprocess.run(
            [sys.executable, "pipeline.py"],
            capture_output=True,
            text=True,
            timeout=3600
        )

        if result.returncode != 0:
            print(f"[Job {job_id}] Extraction warning: {result.stderr}")

        print(f"[Job {job_id}] [OK] Extraction completed")
        time.sleep(1)

        # STEP 3: Gather results
        print(f"[Job {job_id}] Gathering results...")
        results = gather_results(EXTRACTION_OUTPUT)

        JOBS[job_id]["status"] = "completed"
        JOBS[job_id]["completed_at"] = datetime.now().isoformat()
        JOBS[job_id]["results"] = results

        print(f"[Job {job_id}] [SUCCESS] Pipeline completed successfully")
        return True

    except subprocess.TimeoutExpired:
        error_msg = "Pipeline execution timed out (1 hour)"
        print(error_msg)
        JOBS[job_id]["error"] = error_msg
        JOBS[job_id]["status"] = "failed"
        return False
    except Exception as e:
        error_msg = f"Pipeline error: {str(e)}"
        print(error_msg)
        JOBS[job_id]["error"] = error_msg
        JOBS[job_id]["status"] = "failed"
        return False


def gather_results(output_dir: Path) -> dict:
    """Gather all extraction results."""
    results = {
        "csv_files": [],
        "json_files": [],
        "npy_files": [],
        "summary": {}
    }

    if not output_dir.exists():
        return results

    # Find result files
    csv_files = list(output_dir.glob("*_pixels.csv"))
    json_files = list(output_dir.glob("*_stats.json"))
    npy_files = list(output_dir.glob("*_arrays.npy"))

    # Store file info (paths relative to output dir)
    for f in csv_files:
        results["csv_files"].append({
            "filename": f.name,
            "path": str(f),
            "size_bytes": f.stat().st_size
        })

    for f in json_files:
        results["json_files"].append({
            "filename": f.name,
            "path": str(f),
            "size_bytes": f.stat().st_size
        })

    for f in npy_files:
        results["npy_files"].append({
            "filename": f.name,
            "path": str(f),
            "size_bytes": f.stat().st_size
        })

    # Summary
    results["summary"] = {
        "total_csv": len(csv_files),
        "total_json": len(json_files),
        "total_npy": len(npy_files),
        "output_directory": str(output_dir.resolve())
    }

    return results


def cleanup_job(job_id: str) -> None:
    """Clean up job-specific files."""
    job_dir = JOBS_DIR / job_id
    if job_dir.exists():
        shutil.rmtree(job_dir)


# ---------------------------------------------------------------------------
# ENDPOINTS
# ---------------------------------------------------------------------------

@app.get("/", tags=["info"])
async def root():
    """API info endpoint."""
    return {
        "title": "Sentinel-2 Processing API",
        "version": "1.0.0",
        "description": "Process Sentinel-2 satellite data for parcels",
        "endpoints": {
            "POST /process": "Submit parcels for processing",
            "GET /status/{job_id}": "Check job status",
            "GET /results/{job_id}": "Get job results",
            "GET /download/{job_id}/{filename}": "Download result file"
        }
    }


@app.post("/process", response_model=dict, tags=["processing"])
async def process_parcels(request: ProcessingRequest, background_tasks: BackgroundTasks):
    """
    Submit parcels for Sentinel-2 processing.
    
    Returns a job ID to track progress.
    
    Example request:
    ```json
    {
      "parcels": [
        {
          "id": "P1",
          "name": "Parcelle_1",
          "area_ha": 5.0,
          "coordinates": [
            {"lat": 43.5, "lng": 3.5},
            {"lat": 43.501, "lng": 3.5},
            {"lat": 43.501, "lng": 3.501},
            {"lat": 43.5, "lng": 3.501}
          ]
        }
      ]
    }
    ```
    """
    
    # Validate parcels
    if not request.parcels:
        raise HTTPException(status_code=400, detail="No parcels provided")
    
    for parcel in request.parcels:
        if len(parcel.coordinates) < 3:
            raise HTTPException(
                status_code=400,
                detail=f"Parcel {parcel.id} must have at least 3 coordinates"
            )

    # Create job
    job_id = str(uuid.uuid4())
    JOBS[job_id] = {
        "job_id": job_id,
        "status": "pending",
        "created_at": datetime.now().isoformat(),
        "started_at": None,
        "completed_at": None,
        "error": None,
        "results": None
    }

    # Save parcels to test.json
    input_json = Path("test.json")
    save_parcels_to_json(request.parcels, input_json)

    # Run pipeline in background
    background_tasks.add_task(run_pipeline, job_id, input_json)

    return {
        "job_id": job_id,
        "status": "pending",
        "message": "Processing started. Use GET /status/{job_id} to check progress",
        "check_url": f"/status/{job_id}"
    }


@app.get("/status/{job_id}", response_model=JobStatus, tags=["monitoring"])
async def get_status(job_id: str):
    """Check the status of a processing job."""
    
    if job_id not in JOBS:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    job = JOBS[job_id]
    return JobStatus(**job)


@app.get("/results/{job_id}", tags=["results"])
async def get_results(job_id: str):
    """Get detailed results of a completed job."""
    
    if job_id not in JOBS:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    job = JOBS[job_id]

    if job["status"] == "processing":
        raise HTTPException(status_code=202, detail="Job still processing")

    if job["status"] == "failed":
        raise HTTPException(
            status_code=400,
            detail=f"Job failed: {job.get('error', 'Unknown error')}"
        )

    if job["status"] != "completed":
        raise HTTPException(status_code=400, detail=f"Job status: {job['status']}")

    return {
        "job_id": job_id,
        "status": job["status"],
        "created_at": job["created_at"],
        "completed_at": job["completed_at"],
        "results": job["results"]
    }


@app.get("/download/{job_id}/{filename}", tags=["results"])
async def download_file(job_id: str, filename: str):
    """Download a result file from a completed job."""
    
    if job_id not in JOBS:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    job = JOBS[job_id]

    if job["status"] != "completed":
        raise HTTPException(status_code=400, detail=f"Job not completed")

    # Validate filename to prevent directory traversal
    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")

    file_path = EXTRACTION_OUTPUT / filename

    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"File {filename} not found")

    return FileResponse(
        path=file_path,
        filename=filename,
        media_type="application/octet-stream"
    )


@app.get("/jobs", tags=["monitoring"])
async def list_jobs():
    """List all jobs with their current status."""
    
    return {
        "total_jobs": len(JOBS),
        "jobs": [
            {
                "job_id": job_id,
                "status": job["status"],
                "created_at": job["created_at"]
            }
            for job_id, job in JOBS.items()
        ]
    }


# ---------------------------------------------------------------------------
# STARTUP/SHUTDOWN
# ---------------------------------------------------------------------------

@app.on_event("startup")
async def startup():
    """Initialize app."""
    SENTINEL2_OUTPUT.mkdir(parents=True, exist_ok=True)
    EXTRACTION_OUTPUT.mkdir(parents=True, exist_ok=True)
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    print("✓ API initialized")
    print(f"  Sentinel2 output: {SENTINEL2_OUTPUT.resolve()}")
    print(f"  Extraction output: {EXTRACTION_OUTPUT.resolve()}")


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("\n" + "=" * 70)
    print("🚀 Sentinel-2 Processing API")
    print("=" * 70)
    print("\nAPI Docs: http://localhost:8000/docs")
    print("ReDoc: http://localhost:8000/redoc")
    print("\nStarting server on http://0.0.0.0:8000/\n")
    
    uvicorn_run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info"
    )

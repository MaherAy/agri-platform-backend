"""
api.py — FastAPI wrapping the Sentinel-2 pipeline
==================================================
POST /process   → soumet des parcelles, retourne un job_id
GET  /status/{job_id}  → état du job
GET  /results/{job_id} → résultats
GET  /download/{job_id}/{filename} → télécharger un fichier résultat
"""

import json
import shutil
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional
from classify import classify_parcelle
import math
from shapely.geometry import shape, mapping
from shapely.ops import transform
import pyproj

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from uvicorn import run as uvicorn_run

# Import direct du pipeline (pas de subprocess → pas de boucle infinie)
from pipeline import main as run_pipeline_main

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------

SENTINEL2_OUTPUT  = Path("sentinel2_output")
EXTRACTION_OUTPUT = Path("extraction_output")
JOBS_DIR          = Path("jobs")

# Job store in-memory (remplacer par une DB en production)
JOBS: dict[str, dict] = {}

# ---------------------------------------------------------------------------
# MODÈLES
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
    status: str        # pending | processing | completed | failed
    created_at: str
    started_at: Optional[str]  = None
    completed_at: Optional[str] = None
    error: Optional[str]       = None
    results: Optional[dict]    = None

# ---------------------------------------------------------------------------
# APP
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Sentinel-2 Processing API",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000",
                   "http://127.0.0.1:5173", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------------

# ── Helper : calcul surface en hectares depuis GeoJSON ───────
def geojson_to_hectares(geojson_polygon: dict) -> float:
    """Calcule la surface d'un polygone GeoJSON en hectares."""
    try:
        geom = shape(geojson_polygon)
        # Projection UTM pour calcul métrique précis
        wgs84   = pyproj.CRS('EPSG:4326')
        utm     = pyproj.CRS('EPSG:32632')  # UTM Zone 32N (Tunisie)
        project = pyproj.Transformer.from_crs(wgs84, utm,
                                               always_xy=True).transform
        geom_utm = transform(project, geom)
        return round(geom_utm.area / 10000, 2)  # m² → ha
    except Exception:
        return 0.0


# ── Modèle Pydantic pour l'endpoint ─────────────────────────
from pydantic import BaseModel
from typing import Any, Dict

class CartographierRequest(BaseModel):
    polygone_perimetre: Dict[str, Any]  # GeoJSON Polygon
    date: str = "2026-06-15"


def write_input_json(job_id: str, parcels: list[Parcel]) -> Path:
    """Écrit les parcelles dans un fichier JSON propre au job."""
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    path = JOBS_DIR / f"{job_id}_input.json"
    data = {
        "parcels": [
            {
                "id":          p.id,
                "name":        p.name,
                "area_ha":     p.area_ha,
                "coordinates": [{"lat": c.lat, "lng": c.lng} for c in p.coordinates],
            }
            for p in parcels
        ]
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return path


def gather_results() -> dict:
    results = {"csv_files": [], "json_files": [], "npy_files": [], "summary": {}}
    if not EXTRACTION_OUTPUT.exists():
        return results

    for f in EXTRACTION_OUTPUT.glob("*_pixels.csv"):
        results["csv_files"].append({"filename": f.name, "size_bytes": f.stat().st_size})
    for f in EXTRACTION_OUTPUT.glob("*_stats.json"):
        results["json_files"].append({"filename": f.name, "size_bytes": f.stat().st_size})
    for f in EXTRACTION_OUTPUT.glob("*_arrays.npy"):
        results["npy_files"].append({"filename": f.name, "size_bytes": f.stat().st_size})

    results["summary"] = {
        "total_csv":        len(results["csv_files"]),
        "total_json":       len(results["json_files"]),
        "total_npy":        len(results["npy_files"]),
        "output_directory": str(EXTRACTION_OUTPUT.resolve()),
    }
    return results


def execute_pipeline(job_id: str, input_json: Path):
    """
    Exécuté dans un thread de fond.
    Appelle pipeline.main() directement — aucun subprocess, aucune boucle.
    """
    JOBS[job_id]["status"]     = "processing"
    JOBS[job_id]["started_at"] = datetime.now().isoformat()

    try:
        run_pipeline_main(job_id=job_id, input_json=str(input_json))

        JOBS[job_id]["status"]       = "completed"
        JOBS[job_id]["completed_at"] = datetime.now().isoformat()
        JOBS[job_id]["results"]      = gather_results()

    except Exception as e:
        JOBS[job_id]["status"] = "failed"
        JOBS[job_id]["error"]  = str(e)
        print(f"[ERROR][job {job_id}] {e}")

# ---------------------------------------------------------------------------
# ENDPOINTS
# ---------------------------------------------------------------------------
# Note : l'endpoint principal est /api/cartographier qui lance tout le pipeline
@app.post("/api/cartographier")
async def cartographier(request: CartographierRequest):
    """
    1. Reçoit un polygone GeoJSON + date
    2. Lance convert.py (download Sentinel-2) + extract.py
    3. Classifie chaque parcelle avec le modèle RF
    4. Retourne oliveraies + stats
    """
    import uuid, asyncio, subprocess, tempfile, os

    job_id  = str(uuid.uuid4())
    tmp_dir = Path(f"/tmp/cartographier_{job_id}")
    tmp_dir.mkdir(exist_ok=True)

    # ── Étape 1 : Sauvegarder le polygone en test.json ───────
    test_json = {
        "parcels": [{
            "id":          job_id[:8],
            "name":        f"Parcelle_{job_id[:8]}",
            "area_ha":     geojson_to_hectares(request.polygone_perimetre),
            "coordinates": [
                {"lat": coord[1], "lng": coord[0]}
                for coord in
                request.polygone_perimetre.get("coordinates", [[]])[0]
            ],
            "date": request.date
        }]
    }

    test_json_path = tmp_dir / "test.json"
    with open(test_json_path, "w") as f:
        json.dump(test_json, f)

    # ── Étape 2 : Lancer pipeline (convert + extract) ────────
    try:
        result = subprocess.run(
            ["python", "pipeline.py", "--input", str(test_json_path),
             "--output", str(tmp_dir)],
            capture_output=True, text=True, timeout=3600
        )
        if result.returncode != 0:
            return {"error": f"Pipeline failed: {result.stderr}"}
    except subprocess.TimeoutExpired:
        return {"error": "Pipeline timeout (>1h)"}
    except Exception as e:
        return {"error": str(e)}

    # ── Étape 3 : Charger les stats.json générés ─────────────
    json_files = list(tmp_dir.glob("**/*_stats.json"))
    if not json_files:
        return {"error": "Aucun fichier stats.json généré"}

    # ── Étape 4 : Classifier chaque parcelle ─────────────────
    oliveraies = []
    repartition = {"extensif": 0, "intensif": 0, "hyper_intensif": 0}
    surface_totale = 0.0

    for json_path in json_files:
        with open(json_path) as f:
            stats_json = json.load(f)

        # Classification RF
        clf_result = classify_parcelle(stats_json)
        label      = clf_result["label"]
        confiance  = clf_result["confiance"]

        # Surface
        surface_ha = geojson_to_hectares(request.polygone_perimetre)
        surface_totale += surface_ha

        # Mapping label → clé repartition
        rep_key = label  # 'extensif', 'hyper_intensif'
        if label == "neutre":
            rep_key = "intensif"   # adapter selon nomenclature jury
        repartition[rep_key] = repartition.get(rep_key, 0) + 1

        oliveraies.append({
            "polygone":   request.polygone_perimetre,
            "systeme":    label,
            "display":    clf_result["display"],
            "confiance":  confiance,
            "surface_ha": surface_ha,
            "probabilites": clf_result["probabilites"],
        })

    # ── Étape 5 : Stats globales ──────────────────────────────
    stats = {
        "total_oliveraies":  len(oliveraies),
        "surface_totale_ha": round(surface_totale, 2),
        "repartition":       repartition,
    }

    return {
        "job_id":      job_id,
        "oliveraies":  oliveraies,
        "stats":       stats,
    }

@app.get("/", tags=["info"])
async def root():
    return {
        "title": "Sentinel-2 Processing API",
        "version": "1.0.0",
        "endpoints": {
            "POST /process":                   "Soumettre des parcelles",
            "GET  /status/{job_id}":           "État du job",
            "GET  /results/{job_id}":          "Résultats du job",
            "GET  /download/{job_id}/{file}":  "Télécharger un fichier résultat",
            "GET  /jobs":                      "Lister tous les jobs",
        },
    }


@app.post("/process", tags=["processing"])
async def process_parcels(request: ProcessingRequest, background_tasks: BackgroundTasks):
    """
    Soumet des parcelles pour traitement Sentinel-2.

    Body JSON attendu :
    ```json
    {
      "parcels": [
        {
          "id": "P1",
          "name": "Parcelle_1",
          "area_ha": 5.0,
          "coordinates": [
            {"lat": 43.5,   "lng": 3.5},
            {"lat": 43.501, "lng": 3.5},
            {"lat": 43.501, "lng": 3.501},
            {"lat": 43.5,   "lng": 3.501}
          ]
        }
      ]
    }
    ```
    """
    if not request.parcels:
        raise HTTPException(status_code=400, detail="Aucune parcelle fournie")

    for p in request.parcels:
        if len(p.coordinates) < 3:
            raise HTTPException(
                status_code=400,
                detail=f"Parcelle {p.id} doit avoir au moins 3 coordonnées"
            )

    # Créer le job
    job_id = str(uuid.uuid4())
    JOBS[job_id] = {
        "job_id":       job_id,
        "status":       "pending",
        "created_at":   datetime.now().isoformat(),
        "started_at":   None,
        "completed_at": None,
        "error":        None,
        "results":      None,
    }

    # Écrire le JSON d'entrée propre au job
    input_json = write_input_json(job_id, request.parcels)

    # Lancer le pipeline en arrière-plan (thread, pas subprocess)
    background_tasks.add_task(execute_pipeline, job_id, input_json)

    return {
        "job_id":    job_id,
        "status":    "pending",
        "message":   "Traitement démarré. Consultez GET /status/{job_id}",
        "check_url": f"/status/{job_id}",
    }


@app.get("/status/{job_id}", response_model=JobStatus, tags=["monitoring"])
async def get_status(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(status_code=404, detail=f"Job {job_id} introuvable")
    return JobStatus(**JOBS[job_id])



@app.get("/results/{job_id}", tags=["results"])
async def get_results(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(status_code=404, detail=f"Job {job_id} introuvable")

    job = JOBS[job_id]
    if job["status"] == "processing":
        raise HTTPException(status_code=202, detail="Job en cours de traitement")
    if job["status"] == "failed":
        raise HTTPException(status_code=400, detail=f"Job échoué : {job.get('error')}")
    if job["status"] != "completed":
        raise HTTPException(status_code=400, detail=f"Statut : {job['status']}")

    return {
        "job_id":       job_id,
        "status":       job["status"],
        "created_at":   job["created_at"],
        "completed_at": job["completed_at"],
        "results":      job["results"],
    }


@app.get("/download/{job_id}/{filename}", tags=["results"])
async def download_file(job_id: str, filename: str):
    if job_id not in JOBS:
        raise HTTPException(status_code=404, detail=f"Job {job_id} introuvable")
    if JOBS[job_id]["status"] != "completed":
        raise HTTPException(status_code=400, detail="Job non terminé")
    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="Nom de fichier invalide")

    file_path = EXTRACTION_OUTPUT / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"Fichier {filename} introuvable")

    return FileResponse(path=file_path, filename=filename, media_type="application/octet-stream")


@app.get("/jobs", tags=["monitoring"])
async def list_jobs():
    return {
        "total_jobs": len(JOBS),
        "jobs": [
            {"job_id": jid, "status": j["status"], "created_at": j["created_at"]}
            for jid, j in JOBS.items()
        ],
    }

# ---------------------------------------------------------------------------
# STARTUP
# ---------------------------------------------------------------------------

@app.on_event("startup")
async def startup():
    SENTINEL2_OUTPUT.mkdir(parents=True, exist_ok=True)
    EXTRACTION_OUTPUT.mkdir(parents=True, exist_ok=True)
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    print("✓ API initialisée")

# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("\n" + "=" * 70)
    print("🚀 Sentinel-2 Processing API")
    print("=" * 70)
    print("\nDocs : http://localhost:8000/docs")
    print("Démarrage sur http://0.0.0.0:8000/\n")
    uvicorn_run(app, host="0.0.0.0", port=8000, log_level="info")
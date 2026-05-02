"""
convert.py — Téléchargement Sentinel-2 via openEO
==================================================
Usage:
  python convert.py <input_json>        # appelé par pipeline.py
  python convert.py                     # fallback sur test.json
"""

import json
import sys
import time
from pathlib import Path

import openeo
from shapely.geometry import Polygon, mapping

# ---------------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------------

OUTPUT_DIR  = Path("sentinel2_output")
YEAR        = 2024
START_DATE  = f"{YEAR}-05-01"
END_DATE    = f"{YEAR}-06-30"
BANDS       = ["B02", "B03", "B04", "B08", "B11", "SCL"]
RESOLUTION  = 10
OPENEO_BACKEND = "https://openeo.dataspace.copernicus.eu"

# ---------------------------------------------------------------------------
# CONNEXION openEO
# ---------------------------------------------------------------------------

def connect_openeo() -> openeo.Connection:
    print(f"Connexion au backend : {OPENEO_BACKEND}")
    conn = openeo.connect(OPENEO_BACKEND)
    conn.authenticate_oidc()
    print("[OK] Authentification reussie")
    return conn

# ---------------------------------------------------------------------------
# CHARGEMENT DES PARCELLES
# ---------------------------------------------------------------------------

def load_parcels(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    raw_list = data.get("parcels", data) if isinstance(data, dict) else data
    parcels  = []

    for p in raw_list:
        coords = p["coordinates"]
        ring   = [(c["lng"], c["lat"]) for c in coords]
        if ring[0] != ring[-1]:
            ring.append(ring[0])

        poly = Polygon(ring)
        if not poly.is_valid:
            poly = poly.buffer(0)

        parcels.append({
            "id":       p["id"],
            "name":     p.get("name", p["id"]),
            "area_ha":  p.get("area_ha"),
            "geometry": poly,
        })

    print(f"[OK] {len(parcels)} parcelles chargees depuis {path}")
    return parcels

# ---------------------------------------------------------------------------
# MASQUE NUAGES
# ---------------------------------------------------------------------------

def build_cloud_mask(datacube):
    scl        = datacube.band("SCL")
    valid_mask = ((scl >= 4) & (scl <= 5)) | (scl == 7)
    return datacube.mask(~valid_mask)

# ---------------------------------------------------------------------------
# TRAITEMENT D'UNE PARCELLE
# ---------------------------------------------------------------------------

def process_parcel(conn: openeo.Connection, parcel: dict, output_dir: Path):
    name     = parcel["name"].replace(" ", "_")
    geometry = parcel["geometry"]
    geojson  = mapping(geometry)

    minx, miny, maxx, maxy = geometry.bounds
    margin = 0.001
    bbox = {
        "west":  minx - margin,
        "south": miny - margin,
        "east":  maxx + margin,
        "north": maxy + margin,
    }

    print(f"\n> Parcelle : {name}  ({parcel['area_ha']} ha)")
    print(f"  Periode  : {START_DATE} -> {END_DATE}")
    print(f"  BBox     : {bbox}")

    cube = conn.load_collection(
        "SENTINEL2_L2A",
        spatial_extent  = bbox,
        temporal_extent = [START_DATE, END_DATE],
        bands           = BANDS,
        max_cloud_cover = 80,
    )
    cube = cube.resample_spatial(resolution=RESOLUTION, method="near")
    cube = build_cloud_mask(cube)

    result_bands = [b for b in BANDS if b != "SCL"]
    cube = cube.filter_bands(result_bands)
    cube = cube.filter_spatial(geojson)
    cube = cube.reduce_dimension(dimension="t", reducer="median")

    out_path = output_dir / f"{name}_S2_L2A_{YEAR}.tif"
    print(f"  Telechargement -> {out_path} ...")
    cube.download(str(out_path), format="GTiff")
    print(f"  [OK] Sauvegarde : {out_path}")

    return out_path

# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main(input_json: str = None):
    if input_json is None:
        # Priorité : argument CLI > fallback test.json
        input_json = sys.argv[1] if len(sys.argv) > 1 else "test.json"

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    conn    = connect_openeo()
    parcels = load_parcels(input_json)

    results, errors = [], []

    for i, parcel in enumerate(parcels, 1):
        print(f"\n[{i}/{len(parcels)}] Traitement de {parcel['name']} ...")
        try:
            out = process_parcel(conn, parcel, OUTPUT_DIR)
            results.append((parcel["name"], str(out)))
        except Exception as e:
            print(f"  [ERROR] {e}")
            errors.append((parcel["name"], str(e)))
        time.sleep(2)

    print("\n" + "=" * 60)
    print(f"RESULTAT : {len(results)} succes, {len(errors)} erreurs")
    if errors:
        for name, err in errors:
            print(f"  - {name} : {err}")

    return results, errors


if __name__ == "__main__":
    main()
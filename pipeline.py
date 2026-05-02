"""
Pipeline: convert.py -> extract.py -> cleanup .tif files
=========================================================

Workflow:
  1. Run convert.py to download Sentinel-2 data as .tif files
  2. Run extract.py on all .tif files to generate .csv / .json / .npy
  3. Delete the .tif files

Dependencies:
    All dependencies from convert.py and extract.py
"""

import json
import os
import sys
import time
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd
import rasterio
from rasterio.transform import xy

# Fix Windows CP1252 encoding issue — must be called before any print()
sys.stdout.reconfigure(encoding="utf-8")

# ---------------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------------

SENTINEL2_OUTPUT  = Path("sentinel2_output")
EXTRACTION_OUTPUT = Path("extraction_output")

# Facteur de conversion reflectance Sentinel-2 (valeurs brutes / 10000)
SCALE_FACTOR = 10_000.0

# ---------------------------------------------------------------------------
# EXTRACTION FUNCTIONS
# ---------------------------------------------------------------------------

def load_tif(path: str):
    """Charge le GeoTIFF et retourne les arrays + metadonnees."""
    with rasterio.open(path) as src:
        data      = src.read().astype(np.float32)
        nodata    = src.nodata
        bands     = list(src.descriptions)
        transform = src.transform
        crs       = str(src.crs)
        meta      = {
            "fichier":    Path(path).name,
            "bandes":     bands,
            "resolution": src.res,
            "dimensions": {"width": src.width, "height": src.height},
            "crs":        crs,
            "nodata":     nodata,
        }
    return data, bands, nodata, transform, meta


def apply_nodata_mask(data: np.ndarray, nodata: float) -> np.ndarray:
    """Remplace les valeurs NoData par NaN."""
    data = data.copy()
    data[data == nodata] = np.nan
    return data


def scale_reflectance(data: np.ndarray) -> np.ndarray:
    """Convertit les entiers bruts en reflectance [0-1]."""
    return data / SCALE_FACTOR


def compute_ndvi(data: np.ndarray, bands: list) -> np.ndarray:
    """Calcule le NDVI = (NIR - Rouge) / (NIR + Rouge)"""
    nir   = data[bands.index("B08")]
    red   = data[bands.index("B04")]
    denom = nir + red
    with np.errstate(invalid="ignore", divide="ignore"):
        ndvi = np.where(denom != 0, (nir - red) / denom, np.nan)
    return ndvi.astype(np.float32)


def compute_stats(data: np.ndarray, bands: list, ndvi: np.ndarray) -> dict:
    """Calcule les statistiques descriptives pour chaque bande + NDVI."""
    stats = {}
    all_arrays = list(zip(bands, data)) + [("NDVI", ndvi)]

    for name, arr in all_arrays:
        valid = arr[~np.isnan(arr)]
        if len(valid) == 0:
            stats[name] = {"pixels_valides": 0}
            continue
        stats[name] = {
            "pixels_valides": int(len(valid)),
            "min":            float(np.nanmin(arr)),
            "max":            float(np.nanmax(arr)),
            "mean":           float(np.nanmean(arr)),
            "std":            float(np.nanstd(arr)),
            "median":         float(np.nanmedian(arr)),
            "p25":            float(np.nanpercentile(arr, 25)),
            "p75":            float(np.nanpercentile(arr, 75)),
        }
    return stats


def to_pixel_dataframe(
    data: np.ndarray,
    bands: list,
    ndvi: np.ndarray,
    transform,
) -> pd.DataFrame:
    """Cree un DataFrame avec une ligne par pixel valide."""
    valid_mask = ~np.any(np.isnan(data), axis=0)
    rows_idx, cols_idx = np.where(valid_mask)
    xs, ys = xy(transform, rows_idx, cols_idx)

    records = {
        "row": rows_idx,
        "col": cols_idx,
        "x_m": np.array(xs),
        "y_m": np.array(ys),
    }

    for i, band in enumerate(bands):
        records[band] = data[i][valid_mask]

    records["NDVI"] = ndvi[valid_mask]

    return pd.DataFrame(records)


def extract_single_tif(tif_path: str, output_dir: Path) -> bool:
    """Extrait les donnees d'un seul fichier TIF."""
    try:
        tif_path = Path(tif_path)
        stem = tif_path.stem

        print(f"\n  [DATA] Extraction : {tif_path.name}")
        data, bands, nodata, transform, meta = load_tif(str(tif_path))
        print(f"    Shape : {data.shape}")

        # Masque NoData + mise a l'echelle
        data = apply_nodata_mask(data, nodata)
        data = scale_reflectance(data)

        # NDVI
        ndvi = compute_ndvi(data, bands)

        # Statistiques -> JSON
        stats = compute_stats(data, bands, ndvi)
        stats_path = output_dir / f"{stem}_stats.json"
        with open(stats_path, "w", encoding="utf-8") as f:
            json.dump({"meta": meta, "statistiques": stats}, f, indent=2, ensure_ascii=False)
        print(f"    [OK] JSON : {stats_path.name}")

        # DataFrame -> CSV
        df = to_pixel_dataframe(data, bands, ndvi, transform)
        csv_path = output_dir / f"{stem}_pixels.csv"
        df.to_csv(csv_path, index=False, float_format="%.6f")
        print(f"    [OK] CSV  : {csv_path.name} ({len(df):,} pixels)")

        # Array NumPy -> NPY
        npy_path = output_dir / f"{stem}_arrays.npy"
        np.save(str(npy_path), {
            "bands": bands,
            "data":  data,
            "ndvi":  ndvi,
        }, allow_pickle=True)
        print(f"    [OK] NPY  : {npy_path.name}")

        return True

    except Exception as e:
        print(f"    [ERROR] Erreur lors de l'extraction : {e}")
        return False


# ---------------------------------------------------------------------------
# PIPELINE FUNCTIONS
# ---------------------------------------------------------------------------

def run_convert() -> bool:
    """Lance convert.py pour telecharger les donnees Sentinel-2."""
    print("\n" + "=" * 70)
    print("ETAPE 1 : Telechargement Sentinel-2 (convert.py)")
    print("=" * 70)

    try:
        subprocess.run(
            [sys.executable, "convert.py"],
            check=True,
            capture_output=False,
        )
        print("\n[OK] convert.py execute avec succes")
        return True
    except subprocess.CalledProcessError as e:
        print(f"\n[ERROR] Erreur lors de l'execution de convert.py : {e}")
        return False


def extract_all_tifs() -> bool:
    """Traite tous les .tif du dossier sentinel2_output/."""
    print("\n" + "=" * 70)
    print("ETAPE 2 : Extraction des donnees de tous les .tif")
    print("=" * 70)

    EXTRACTION_OUTPUT.mkdir(parents=True, exist_ok=True)

    tif_files = list(SENTINEL2_OUTPUT.glob("*.tif"))

    if not tif_files:
        print(f"\n[WARNING] Aucun fichier .tif trouve dans {SENTINEL2_OUTPUT}/")
        return False

    print(f"\n[DIR] {len(tif_files)} fichier(s) .tif detecte(s) :\n")
    for tif in tif_files:
        print(f"   - {tif.name}")

    success_count = 0
    for i, tif_path in enumerate(tif_files, 1):
        print(f"\n[{i}/{len(tif_files)}]", end=" ")
        if extract_single_tif(str(tif_path), EXTRACTION_OUTPUT):
            success_count += 1

    print(f"\n\n[OK] {success_count}/{len(tif_files)} fichier(s) traite(s)")
    return success_count == len(tif_files)


def cleanup_tifs():
    """Supprime tous les fichiers .tif apres extraction."""
    print("\n" + "=" * 70)
    print("ETAPE 3 : Suppression des fichiers .tif")
    print("=" * 70)

    tif_files = list(SENTINEL2_OUTPUT.glob("*.tif"))

    if not tif_files:
        print("\n[WARNING] Aucun fichier .tif a supprimer")
        return

    print(f"\n[DELETE] Suppression de {len(tif_files)} fichier(s) :\n")
    for tif in tif_files:
        try:
            tif.unlink()
            print(f"   [OK] Supprime : {tif.name}")
        except Exception as e:
            print(f"   [ERROR] Erreur lors de la suppression de {tif.name} : {e}")

    print("\n[OK] Nettoyage termine")


def main():
    """Execute le pipeline complet."""
    print("\n" + "=" * 70)
    print("[PIPELINE] CONVERT -> EXTRACT -> CLEANUP")
    print("=" * 70)

    # ETAPE 1 : Convert
    if not run_convert():
        print("\n[ERROR] Pipeline interrompu : convert.py a echoue")
        return

    time.sleep(1)

    # ETAPE 2 : Extract
    if not extract_all_tifs():
        print("\n[WARNING] Pipeline partiellement echoue : certaines extractions ont echoue")

    time.sleep(1)

    # ETAPE 3 : Cleanup
    cleanup_tifs()

    # Resume final
    print("\n" + "=" * 70)
    print("[OK] PIPELINE TERMINE")
    print("=" * 70)
    print(f"\n[RESULTS] Donnees extraites dans : {EXTRACTION_OUTPUT.resolve()}/")

    csv_files  = list(EXTRACTION_OUTPUT.glob("*_pixels.csv"))
    json_files = list(EXTRACTION_OUTPUT.glob("*_stats.json"))
    npy_files  = list(EXTRACTION_OUTPUT.glob("*_arrays.npy"))

    print(f"\n   CSV  : {len(csv_files)} fichier(s)")
    print(f"   JSON : {len(json_files)} fichier(s)")
    print(f"   NPY  : {len(npy_files)} fichier(s)")


if __name__ == "__main__":
    main()
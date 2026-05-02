"""
extract.py — Extraction des données GeoTIFF Sentinel-2
=======================================================
Usage:
  python extract.py <tif_dir> <output_dir>     # appelé par pipeline.py
  python extract.py                             # fallback sur chemins par défaut
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.transform import xy

sys.stdout.reconfigure(encoding="utf-8")

# ---------------------------------------------------------------------------
# CONFIGURATION (fallback si pas d'arguments CLI)
# ---------------------------------------------------------------------------

DEFAULT_TIF_DIR    = Path("sentinel2_output")
DEFAULT_OUTPUT_DIR = Path("extraction_output")
SCALE_FACTOR       = 10_000.0

# ---------------------------------------------------------------------------
# FONCTIONS D'EXTRACTION
# ---------------------------------------------------------------------------

def load_tif(path: str):
    with rasterio.open(path) as src:
        data      = src.read().astype(np.float32)
        nodata    = src.nodata
        bands     = list(src.descriptions)
        transform = src.transform
        crs       = str(src.crs)
        meta = {
            "fichier":    Path(path).name,
            "bandes":     bands,
            "resolution": src.res,
            "dimensions": {"width": src.width, "height": src.height},
            "crs":        crs,
            "nodata":     nodata,
        }
    return data, bands, nodata, transform, meta


def apply_nodata_mask(data: np.ndarray, nodata: float) -> np.ndarray:
    data = data.copy()
    data[data == nodata] = np.nan
    return data


def scale_reflectance(data: np.ndarray) -> np.ndarray:
    return data / SCALE_FACTOR


def compute_ndvi(data: np.ndarray, bands: list) -> np.ndarray:
    nir   = data[bands.index("B08")]
    red   = data[bands.index("B04")]
    denom = nir + red
    with np.errstate(invalid="ignore", divide="ignore"):
        ndvi = np.where(denom != 0, (nir - red) / denom, np.nan)
    return ndvi.astype(np.float32)


def compute_stats(data: np.ndarray, bands: list, ndvi: np.ndarray) -> dict:
    stats = {}
    for name, arr in list(zip(bands, data)) + [("NDVI", ndvi)]:
        valid = arr[~np.isnan(arr)]
        if len(valid) == 0:
            stats[name] = {"pixels_valides": 0}
            continue
        stats[name] = {
            "pixels_valides": int(len(valid)),
            "min":    float(np.nanmin(arr)),
            "max":    float(np.nanmax(arr)),
            "mean":   float(np.nanmean(arr)),
            "std":    float(np.nanstd(arr)),
            "median": float(np.nanmedian(arr)),
            "p25":    float(np.nanpercentile(arr, 25)),
            "p75":    float(np.nanpercentile(arr, 75)),
        }
    return stats


def to_pixel_dataframe(data, bands, ndvi, transform) -> pd.DataFrame:
    valid_mask     = ~np.any(np.isnan(data), axis=0)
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


def extract_single_tif(tif_path: Path, output_dir: Path) -> bool:
    try:
        stem = tif_path.stem
        print(f"\n  [DATA] Extraction : {tif_path.name}")

        data, bands, nodata, transform, meta = load_tif(str(tif_path))
        print(f"    Shape : {data.shape}")

        data = apply_nodata_mask(data, nodata)
        data = scale_reflectance(data)
        ndvi = compute_ndvi(data, bands)

        # JSON stats
        stats      = compute_stats(data, bands, ndvi)
        stats_path = output_dir / f"{stem}_stats.json"
        with open(stats_path, "w", encoding="utf-8") as f:
            json.dump({"meta": meta, "statistiques": stats}, f, indent=2, ensure_ascii=False)
        print(f"    [OK] JSON : {stats_path.name}")

        # CSV pixels
        df       = to_pixel_dataframe(data, bands, ndvi, transform)
        csv_path = output_dir / f"{stem}_pixels.csv"
        df.to_csv(csv_path, index=False, float_format="%.6f")
        print(f"    [OK] CSV  : {csv_path.name} ({len(df):,} pixels)")

        # NPY array
        npy_path = output_dir / f"{stem}_arrays.npy"
        np.save(str(npy_path), {"bands": bands, "data": data, "ndvi": ndvi}, allow_pickle=True)
        print(f"    [OK] NPY  : {npy_path.name}")

        return True

    except Exception as e:
        print(f"    [ERROR] {e}")
        return False


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main(tif_dir: Path = None, output_dir: Path = None):
    # Priorité : arguments fonction > CLI > fallback
    if tif_dir is None:
        tif_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_TIF_DIR
    if output_dir is None:
        output_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_OUTPUT_DIR

    output_dir.mkdir(parents=True, exist_ok=True)

    tif_files = list(tif_dir.glob("*.tif"))
    if not tif_files:
        print(f"[WARNING] Aucun fichier .tif dans {tif_dir}/")
        return 0, 0

    print(f"\n[DIR] {len(tif_files)} fichier(s) .tif detecte(s) dans {tif_dir}/")

    success = 0
    for i, tif_path in enumerate(tif_files, 1):
        print(f"\n[{i}/{len(tif_files)}]", end=" ")
        if extract_single_tif(tif_path, output_dir):
            success += 1

    print(f"\n\n[OK] {success}/{len(tif_files)} fichier(s) traite(s)")
    return success, len(tif_files)


if __name__ == "__main__":
    main()
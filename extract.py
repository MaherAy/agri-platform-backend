"""
Extraction des donnees numeriques d'un fichier GeoTIFF Sentinel-2
==================================================================
Input  : fichier .tif (ex: Parcelle_5_S2_L2A_2024.tif)
Outputs:
  - CSV  : une ligne par pixel valide  (x, y, B02, B03, B04, B08, B11, NDVI)
  - JSON : statistiques par bande      (min, max, mean, std, mediane)
  - NPY  : array NumPy brut            (5 bandes x H x W)

Dependances :
    pip install rasterio numpy pandas
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.transform import xy

# Fix Windows CP1252 encoding issue
sys.stdout.reconfigure(encoding="utf-8")

# ---------------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------------

INPUT_TIF  = "sentinel2_output/Parcelle_1_S2_L2A_2024.tif"
OUTPUT_DIR = Path("extraction_output")

# Facteur de conversion reflectance Sentinel-2 (valeurs brutes / 10000)
SCALE_FACTOR = 10_000.0

# ---------------------------------------------------------------------------
# FONCTIONS
# ---------------------------------------------------------------------------

def load_tif(path: str):
    """Charge le GeoTIFF et retourne les arrays + metadonnees."""
    with rasterio.open(path) as src:
        data      = src.read().astype(np.float32)   # shape: (bands, H, W)
        nodata    = src.nodata
        bands     = list(src.descriptions)           # ['B02','B03','B04','B08','B11']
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
    """
    Calcule le NDVI = (NIR - Rouge) / (NIR + Rouge)
    NIR  = B08, Rouge = B04
    Resultat : array 2D (H, W), NaN la ou les donnees manquent
    """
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
    """
    Cree un DataFrame avec une ligne par pixel valide.
    Colonnes : row, col, x (m), y (m), B02...B11, NDVI
    """
    valid_mask = ~np.any(np.isnan(data), axis=0)  # (H, W)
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


# ---------------------------------------------------------------------------
# POINT D'ENTREE
# ---------------------------------------------------------------------------

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    stem = Path(INPUT_TIF).stem  # ex: "Parcelle_1_S2_L2A_2024"

    # 1. Chargement
    print(f"Lecture de {INPUT_TIF} ...")
    data, bands, nodata, transform, meta = load_tif(INPUT_TIF)
    print(f"  Shape brut : {data.shape}  ({data.shape[0]} bandes x {data.shape[1]} x {data.shape[2]})")

    # 2. Masque NoData + mise a l'echelle reflectance
    data = apply_nodata_mask(data, nodata)
    data = scale_reflectance(data)

    # 3. NDVI
    ndvi = compute_ndvi(data, bands)
    print(f"  NDVI calcule : mean={float(np.nanmean(ndvi)):.3f}  "
          f"min={float(np.nanmin(ndvi)):.3f}  max={float(np.nanmax(ndvi)):.3f}")

    # 4. Statistiques -> JSON
    stats = compute_stats(data, bands, ndvi)
    stats_path = OUTPUT_DIR / f"{stem}_stats.json"
    with open(stats_path, "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "statistiques": stats}, f, indent=2, ensure_ascii=False)
    print(f"\n[OK] Statistiques -> {stats_path}")

    # Affichage console
    print(f"\n{'Bande':<8} {'Min':>8} {'Max':>8} {'Moyenne':>10} {'Mediane':>10} {'Std':>8}")
    print("-" * 56)
    for band, s in stats.items():
        if "mean" in s:
            print(f"{band:<8} {s['min']:>8.4f} {s['max']:>8.4f} {s['mean']:>10.4f} {s['median']:>10.4f} {s['std']:>8.4f}")

    # 5. DataFrame pixel -> CSV
    print("\nConstruction du tableau pixel par pixel ...")
    df = to_pixel_dataframe(data, bands, ndvi, transform)
    csv_path = OUTPUT_DIR / f"{stem}_pixels.csv"
    df.to_csv(csv_path, index=False, float_format="%.6f")
    print(f"[OK] CSV ({len(df):,} pixels valides) -> {csv_path}")

    # 6. Array NumPy brut -> .npy
    npy_path = OUTPUT_DIR / f"{stem}_arrays.npy"
    np.save(str(npy_path), {
        "bands": bands,
        "data":  data,
        "ndvi":  ndvi,
    }, allow_pickle=True)
    print(f"[OK] NumPy array -> {npy_path}")

    print("\nExtraction terminee !")


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------------------
# EXEMPLE D'UTILISATION APRES EXTRACTION
# ---------------------------------------------------------------------------
#
# import pandas as pd
# import numpy as np
#
# # Lire le CSV pixel par pixel
# df = pd.read_csv("extraction_output/Parcelle_1_S2_L2A_2024_pixels.csv")
# print(df.head())
#
# # Filtrer les pixels avec NDVI > 0.3 (vegetation active)
# oliviers = df[df["NDVI"] > 0.3]
# print(f"Pixels oliviers potentiels : {len(oliviers)}")
#
# # Recharger les arrays NumPy
# loaded = np.load("extraction_output/Parcelle_1_S2_L2A_2024_arrays.npy", allow_pickle=True).item()
# ndvi_2d = loaded["ndvi"]   # array 2D pour affichage cartographique
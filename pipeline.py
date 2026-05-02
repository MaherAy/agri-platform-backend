"""
pipeline.py — Orchestrateur : convert -> extract -> cleanup
============================================================
Usage:
  python pipeline.py <job_id> <input_json>
  python pipeline.py                          # fallback test.json
"""

import sys
import time
from pathlib import Path

# Import direct des fonctions (pas de subprocess = pas de boucle infinie)
from convert import main as run_convert
from extract import main as run_extract

SENTINEL2_OUTPUT  = Path("sentinel2_output")
EXTRACTION_OUTPUT = Path("extraction_output")

# ---------------------------------------------------------------------------

def cleanup_tifs():
    tif_files = list(SENTINEL2_OUTPUT.glob("*.tif"))
    if not tif_files:
        print("\n[WARNING] Aucun fichier .tif a supprimer")
        return

    print(f"\n[DELETE] Suppression de {len(tif_files)} fichier(s) :")
    for tif in tif_files:
        try:
            tif.unlink()
            print(f"   [OK] Supprime : {tif.name}")
        except Exception as e:
            print(f"   [ERROR] {tif.name} : {e}")


def main(job_id: str = None, input_json: str = None):
    # Arguments : priorité fonction > CLI > fallback
    if job_id is None:
        job_id = sys.argv[1] if len(sys.argv) > 1 else "local"
    if input_json is None:
        input_json = sys.argv[2] if len(sys.argv) > 2 else "test.json"

    print("\n" + "=" * 70)
    print(f"[PIPELINE] job_id={job_id}  input={input_json}")
    print("=" * 70)

    # ETAPE 1 : Convert (téléchargement Sentinel-2)
    print("\n" + "=" * 70)
    print("ETAPE 1 : Telechargement Sentinel-2")
    print("=" * 70)
    try:
        run_convert(input_json=input_json)
    except Exception as e:
        print(f"\n[ERROR] convert échoué : {e}")
        raise

    time.sleep(1)

    # ETAPE 2 : Extraction de tous les .tif produits
    print("\n" + "=" * 70)
    print("ETAPE 2 : Extraction des données")
    print("=" * 70)
    success, total = run_extract(
        tif_dir    = SENTINEL2_OUTPUT,
        output_dir = EXTRACTION_OUTPUT,
    )
    if success < total:
        print(f"\n[WARNING] {total - success} extraction(s) ont échoué")

    time.sleep(1)

    # ETAPE 3 : Suppression des .tif
    print("\n" + "=" * 70)
    print("ETAPE 3 : Nettoyage .tif")
    print("=" * 70)
    cleanup_tifs()

    # Résumé
    csv_files  = list(EXTRACTION_OUTPUT.glob("*_pixels.csv"))
    json_files = list(EXTRACTION_OUTPUT.glob("*_stats.json"))
    npy_files  = list(EXTRACTION_OUTPUT.glob("*_arrays.npy"))

    print("\n" + "=" * 70)
    print(f"[OK] PIPELINE TERMINE  (job_id={job_id})")
    print("=" * 70)
    print(f"\n  CSV  : {len(csv_files)} fichier(s)")
    print(f"  JSON : {len(json_files)} fichier(s)")
    print(f"  NPY  : {len(npy_files)} fichier(s)")
    print(f"  Dossier : {EXTRACTION_OUTPUT.resolve()}/")


if __name__ == "__main__":
    main()
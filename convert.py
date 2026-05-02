import json
import os
import time
from pathlib import Path

import numpy as np
import openeo
from openeo.processes import array_element, if_, lte, gte, and_
from shapely.geometry import Polygon, mapping

# ---------------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------------

INPUT_JSON   = "test.json"  # chemin vers votre fichier
OUTPUT_DIR   = Path("sentinel2_output")           # dossier de sortie
YEAR         = 2024                               # année de référence
START_DATE   = f"{YEAR}-05-01"
END_DATE     = f"{YEAR}-06-30"

# Bandes à télécharger (B11 = SWIR, utile pour stress hydrique olivier)
BANDS = ["B02", "B03", "B04", "B08", "B11", "SCL"]

# Résolution cible en mètres (10m natif pour B2/B3/B4/B8, 20m pour B11/SCL)
RESOLUTION = 10  # tout sera rééchantillonné à 10m

# Classe SCL à EXCLURE (nuages, ombres, neige…)
# SCL classes: 0=NoData, 1=Sat, 2=Shadow, 3=Cloud_shadow, 4=Vegetation,
#              5=Not_veg, 6=Water, 7=Unclassified, 8=Cloud_med, 9=Cloud_high,
#              10=Thin_cirrus, 11=Snow
SCL_INVALID = [0, 1, 2, 3, 8, 9, 10, 11]

# openEO backend Copernicus (accès gratuit avec compte EGI/CDSE)
# Créez un compte sur : https://dataspace.copernicus.eu/
OPENEO_BACKEND = "https://openeo.dataspace.copernicus.eu"

# ---------------------------------------------------------------------------
# Connexion openEO
# ---------------------------------------------------------------------------
# IMPORTANT : la première connexion ouvre un navigateur pour authentification
# OIDC (OAuth2). Aucun mot de passe n'est stocké en clair.
# Après la première auth, un token est mis en cache dans ~/.config/openeo/
# Pas besoin de fournir d'email ou de mot de passe dans le code.

def connect_openeo() -> openeo.Connection:
    """Connexion au backend openEO Copernicus Data Space."""
    print(f"Connexion au backend : {OPENEO_BACKEND}")
    conn = openeo.connect(OPENEO_BACKEND)

    # authenticate_oidc() : tente d'abord le token caché, sinon ouvre navigateur
    conn.authenticate_oidc()
    print("[OK] Authentification reussie")
    return conn


# ---------------------------------------------------------------------------
# Lecture et conversion des parcelles
# ---------------------------------------------------------------------------

def load_parcels(path: str) -> list[dict]:
    """Charge les parcelles depuis le JSON propriétaire."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    parcels = []
    raw_list = data.get("parcels", data) if isinstance(data, dict) else data

    for p in raw_list:
        coords = p["coordinates"]  # liste de {lat, lng}
        # Conversion en liste (lng, lat) pour Shapely/GeoJSON (x=lng, y=lat)
        ring = [(c["lng"], c["lat"]) for c in coords]
        # Fermer le polygone si nécessaire
        if ring[0] != ring[-1]:
            ring.append(ring[0])

        poly = Polygon(ring)
        if not poly.is_valid:
            poly = poly.buffer(0)  # auto-correction géométrie invalide

        parcels.append({
            "id":      p["id"],
            "name":    p.get("name", p["id"]),
            "area_ha": p.get("area_ha"),
            "geometry": poly,
        })

    print(f"[OK] {len(parcels)} parcelles chargees")
    return parcels


# ---------------------------------------------------------------------------
# Construction du masque nuages SCL
# ---------------------------------------------------------------------------

def build_cloud_mask(datacube):
    """
    Masque les pixels nuageux/invalides en utilisant la bande SCL.
    Retourne un datacube avec les pixels invalides mis à NaN.
    """
    scl = datacube.band("SCL")

    # Construire un masque : True = pixel VALIDE
    # On garde : 4 (végétation), 5 (sol nu), 7 (non classifié)
    # Exclus : 6 (eau) + 0,1,2,3,8,9,10,11 (nuages, ombres, neige...)
    valid_mask = (
        ((scl >= 4) & (scl <= 5)) | (scl == 7)
    )

    # Appliquer le masque sur toutes les bandes (NaN sur pixels invalides)
    masked = datacube.mask(~valid_mask)
    return masked


# ---------------------------------------------------------------------------
# Traitement d'une parcelle
# ---------------------------------------------------------------------------

def process_parcel(conn: openeo.Connection, parcel: dict, output_dir: Path):
    """Télécharge et sauvegarde les bandes S2 pour une parcelle."""

    name     = parcel["name"].replace(" ", "_")
    geometry = parcel["geometry"]
    geojson  = mapping(geometry)  # dict GeoJSON

    # Bounding box avec une petite marge (100m ≈ 0.001°)
    minx, miny, maxx, maxy = geometry.bounds
    margin = 0.001
    bbox = {
        "west":  minx - margin,
        "south": miny - margin,
        "east":  maxx + margin,
        "north": maxy + margin,
    }

    print(f"\n> Parcelle : {name}  ({parcel['area_ha']:.1f} ha)")
    print(f"  Periode  : {START_DATE} -> {END_DATE}")
    print(f"  BBox     : {bbox}")

    # 1. Chargement de la collection Sentinel-2 L2A
    cube = conn.load_collection(
        "SENTINEL2_L2A",
        spatial_extent  = bbox,
        temporal_extent = [START_DATE, END_DATE],
        bands           = BANDS,
        max_cloud_cover = 80,   # pré-filtre côté serveur (%)
    )

    # 2. Rééchantillonnage à 10m (B11 et SCL sont en 20m natif)
    cube = cube.resample_spatial(resolution=RESOLUTION, method="near")

    # 3. Masquage nuages via SCL
    cube = build_cloud_mask(cube)

    # 4. Suppression de la bande SCL du résultat final (utile seulement pour le masque)
    result_bands = [b for b in BANDS if b != "SCL"]
    cube = cube.filter_bands(result_bands)

    # 5. Découpe exacte sur le polygone de la parcelle
    cube = cube.filter_spatial(geojson)

    # 6. Réduction temporelle : médiane sur la période (robuste aux nuages résiduels)
    cube_median = cube.reduce_dimension(dimension="t", reducer="median")

    # 7. Sauvegarde
    out_path = output_dir / f"{name}_S2_L2A_{YEAR}.tif"

    print(f"  Telechargement -> {out_path} ...")
    cube_median.download(str(out_path), format="GTiff")
    print(f"  [OK] Sauvegarde : {out_path}")

    return out_path


# ---------------------------------------------------------------------------
# POINT D'ENTRÉE
# ---------------------------------------------------------------------------

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Connexion
    conn = connect_openeo()

    # Chargement des parcelles
    parcels = load_parcels(INPUT_JSON)

    # Traitement parcelle par parcelle
    results = []
    errors  = []

    for i, parcel in enumerate(parcels, 1):
        print(f"\n[{i}/{len(parcels)}] Traitement de {parcel['name']} ...")
        try:
            out = process_parcel(conn, parcel, OUTPUT_DIR)
            results.append((parcel["name"], str(out)))
        except Exception as e:
            print(f"  [ERROR] Erreur : {e}")
            errors.append((parcel["name"], str(e)))
        # Pause courte pour ne pas surcharger l'API
        time.sleep(2)

    # Rapport final
    print("\n" + "=" * 60)
    print(f"RÉSULTAT : {len(results)} succès, {len(errors)} erreurs")
    if errors:
        print("\nErreurs :")
        for name, err in errors:
            print(f"  - {name} : {err}")

    print(f"\nFichiers dans : {OUTPUT_DIR.resolve()}")
    for name, path in results:
        print(f"  {name} -> {path}")


if __name__ == "__main__":
    main()



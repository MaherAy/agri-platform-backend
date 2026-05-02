# classify.py
import joblib
import numpy as np
import json
from pathlib import Path

# ── Chargement des modèles ───────────────────────────────────
BASE = Path(__file__).parent / 'models'
rf_pipeline  = joblib.load(BASE / 'rf_pipeline.pkl')
imputer      = joblib.load(BASE / 'imputer.pkl')
feature_cols = joblib.load(BASE / 'feature_columns.pkl')

# ── Patch compatibilité sklearn (version mismatch) ───────────
if not hasattr(imputer, '_fill_dtype'):
    imputer._fill_dtype = getattr(imputer, '_fit_dtype', np.float64)
# ─────────────────────────────────────────────────────────────

LABEL_MAP = {
    'neutre':         '🟡 Neutre (non-oliveraie)',
    'extensif':       '🟢 Extensif (1-3 t/ha)',
    'hyper_intensif': '🔴 Hyper-intensif irrigué (10-15 t/ha)',
}

def extract_features_from_stats(stats_json: dict) -> np.ndarray:
    """
    Extrait les 23 features depuis un stats.json
    (le même format que tes fichiers *_stats.json)
    """
    eps = 1e-6
    stat = stats_json.get('statistiques', {})

    def get(band, key):
        return stat.get(band, {}).get(key, np.nan)

    # Bandes brutes
    B02 = get('B02', 'mean')
    B03 = get('B03', 'mean')
    B04 = get('B04', 'mean')
    B08 = get('B08', 'mean')
    B11 = get('B11', 'mean')

    # Indices spectraux
    NDVI       = get('NDVI', 'mean')
    NDWI       = (B03 - B08) / (B03 + B08 + eps)
    NDRE_proxy = (B08 - B04) / (B08 + B04 + eps)
    EVI        = 2.5 * (B08 - B04) / (B08 + 6*B04 - 7.5*B02 + 1 + eps)
    SAVI       = 1.5 * (B08 - B04) / (B08 + B04 + 0.5 + eps)

    # NDVI stats
    ndvi_min       = get('NDVI', 'min')
    ndvi_max       = get('NDVI', 'max')
    ndvi_std       = get('NDVI', 'std')
    ndvi_median    = get('NDVI', 'median')
    ndvi_p25       = get('NDVI', 'p25')
    ndvi_p75       = get('NDVI', 'p75')
    ndvi_amplitude = ndvi_max - ndvi_min

    # GLCM : non disponible depuis stats.json seul
    # → on met des valeurs moyennes (neutres) issues du training
    glcm_defaults = {
        'glcm_contrast':      83.0,
        'glcm_dissimilarity':  6.5,
        'glcm_homogeneity':    0.35,
        'glcm_energy':         0.45,
        'glcm_correlation':    0.57,
        'glcm_ASM':            0.21,
    }

    features = [
        NDVI, NDWI, NDRE_proxy, EVI, SAVI,
        B02, B03, B04, B08, B11,
        ndvi_min, ndvi_max, ndvi_std, ndvi_median,
        ndvi_p25, ndvi_p75, ndvi_amplitude,
        glcm_defaults['glcm_contrast'],
        glcm_defaults['glcm_dissimilarity'],
        glcm_defaults['glcm_homogeneity'],
        glcm_defaults['glcm_energy'],
        glcm_defaults['glcm_correlation'],
        glcm_defaults['glcm_ASM'],
    ]

    return np.array(features).reshape(1, -1)


def classify_parcelle(stats_json: dict) -> dict:
    """
    Prend un stats.json et retourne la classification.
    C'est la fonction principale à appeler depuis api.py
    """
    X = extract_features_from_stats(stats_json)
    X = imputer.transform(X)

    label     = rf_pipeline.predict(X)[0]
    probas    = rf_pipeline.predict_proba(X)[0]
    classes   = rf_pipeline.classes_
    confiance = float(probas.max())

    return {
        'label':     label,
        'display':   LABEL_MAP[label],
        'confiance': round(confiance, 3),
        'probabilites': {
            cls: round(float(p), 3)
            for cls, p in zip(classes, probas)
        }
    }
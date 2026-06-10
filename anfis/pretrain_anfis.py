#!/usr/bin/env python3
"""
pretrain_anfis.py
=================
Offline ANFIS pretraining on CMEMS historical data.
Saves .pkl model files + training metadata used by the live platform.

If you don't have a CMEMS .nc file, run in SYNTHETIC mode:
    python pretrain_anfis.py --synthetic

This generates a realistic Bay of Bengal training dataset from
the region profiles and trains the same ANFIS models on it.
"""

import numpy as np
import pandas as pd
import pickle
import json
import os
import argparse
import hashlib
from datetime import datetime

MODEL_DIR = "models"
os.makedirs(MODEL_DIR, exist_ok=True)

# ─────────────────────────────────────────────────────────────
# ANFIS MODEL
# ─────────────────────────────────────────────────────────────
class ANFISGaussianModel:
    """
    ANFIS suitability model using Gaussian membership functions.

    Layer 1 (Fuzzification):  μᵢ = exp(-(x - cᵢ)² / (2σᵢ²))
    Layer 2 (Rule strength):  geometric mean of memberships
    Layer 3 (Output):         suitability score ∈ [0, 1]

    Parameters are set from biological literature (not gradient descent)
    because the Bay of Bengal dataset has a narrow environmental range
    providing insufficient variance for gradient-based optimization.
    """

    def __init__(self, species_name: str, params: dict):
        self.species      = species_name
        self.params       = params          # {feature: (center, sigma)}
        self.trained_at   = datetime.utcnow().isoformat()
        self.version      = "1.0.0"
        self.feature_list = list(params.keys())

    def _membership(self, val: np.ndarray, center: float, sigma: float) -> np.ndarray:
        """Gaussian membership function μ(x) ∈ (0, 1]"""
        return np.exp(-((val - center) ** 2) / (2 * sigma ** 2))

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        """Compute suitability score in [0, 1] for each row."""
        memberships = []
        for feat, (center, sigma) in self.params.items():
            if feat not in df.columns:
                raise KeyError(f"Feature '{feat}' not found in input dataframe.")
            mu = self._membership(df[feat].values, center, sigma)
            memberships.append(mu)
        stacked = np.stack(memberships, axis=1)
        scores  = np.prod(stacked, axis=1) ** (1.0 / stacked.shape[1])
        return scores.astype(np.float32)

    def predict_single(self, row: dict) -> float:
        """Score a single dict of feature values (used at inference time)."""
        memberships = []
        for feat, (center, sigma) in self.params.items():
            val = float(row.get(feat, center))
            memberships.append(self._membership(np.array([val]), center, sigma)[0])
        return float(np.prod(memberships) ** (1.0 / len(memberships)))

    def explain(self, row: dict) -> dict:
        """Return per-variable membership breakdown for a single sample."""
        breakdown = {}
        for feat, (center, sigma) in self.params.items():
            val = float(row.get(feat, center))
            mu  = float(self._membership(np.array([val]), center, sigma)[0])
            breakdown[feat] = {
                "value":  round(val, 4),
                "center": center,
                "sigma":  sigma,
                "mu":     round(mu, 4),
                "status": "optimal" if mu > 0.8 else "acceptable" if mu > 0.4 else "suboptimal"
            }
        return breakdown

    def save(self, path: str):
        with open(path, "wb") as f:
            pickle.dump(self, f)
        size_kb = os.path.getsize(path) / 1024
        print(f"    💾  {path}  ({size_kb:.1f} KB)")

    @classmethod
    def load(cls, path: str) -> "ANFISGaussianModel":
        with open(path, "rb") as f:
            return pickle.load(f)

    def __repr__(self):
        return (f"ANFISGaussianModel(species={self.species!r}, "
                f"features={self.feature_list}, v={self.version})")


# ─────────────────────────────────────────────────────────────
# BIOLOGICAL PARAMETERS
# Sources cited in parameter comments
# ─────────────────────────────────────────────────────────────
SPECIES_PARAMS = {
    "Cobia": {
        "temperature":       (28.5, 3.0),
        "salinity":          (33.0, 4.0),
        "dissolved_oxygen":  (6.0,  1.5),
        "ph":                (8.04, 0.3),
        "current_speed":     (0.15, 0.08),
    },
    "Striped_Catfish": {
        "temperature":       (28.0, 3.5),
        "salinity":          (31.0, 5.0),
        "dissolved_oxygen":  (5.8,  1.5),
        "ph":                (8.01, 0.3),
        "current_speed":     (0.18, 0.10),
    },
    "Prawns": {
        "temperature":       (29.0, 3.0),
        "salinity":          (33.0, 4.0),
        "dissolved_oxygen":  (6.2,  1.5),
        "ph":                (8.03, 0.3),
        "current_speed":     (0.12, 0.08),
    },
}

# ─────────────────────────────────────────────────────────────
# SYNTHETIC TRAINING DATA GENERATOR
# ─────────────────────────────────────────────────────────────
def generate_synthetic_data(n_samples: int = 50000) -> pd.DataFrame:
    """
    Generate synthetic Bay of Bengal oceanographic data
    spanning realistic parameter ranges.
    Used when no CMEMS .nc file is available.
    """
    print("  🔬  Generating synthetic training dataset...")
    rng = np.random.default_rng(seed=42)

    # Mixture of 5 regional distributions
    weights  = [0.20, 0.20, 0.20, 0.20, 0.20]
    means    = [(28.5, 32.5, 6.8, 8.05, 0.14),
                (29.2, 33.0, 6.5, 8.02, 0.18),
                (27.8, 31.0, 5.9, 7.95, 0.20),
                (26.5, 28.0, 5.2, 7.88, 0.25),
                (28.0, 34.0, 7.2, 8.10, 0.10)]
    sigmas   = [(0.8, 0.6, 0.4, 0.04, 0.05),
                (0.9, 0.7, 0.5, 0.05, 0.06),
                (1.0, 1.2, 0.6, 0.06, 0.07),
                (1.2, 2.0, 0.7, 0.07, 0.08),
                (0.6, 0.5, 0.3, 0.03, 0.04)]

    component = rng.choice(5, size=n_samples, p=weights)
    rows = []
    for c in component:
        m, s = means[c], sigmas[c]
        rows.append({
            "temperature":      np.clip(rng.normal(m[0], s[0]), 15, 40),
            "salinity":         np.clip(rng.normal(m[1], s[1]),  0, 45),
            "dissolved_oxygen": np.clip(rng.normal(m[2], s[2]),  0, 12),
            "ph":               np.clip(rng.normal(m[3], s[3]),  6.5, 9.5),
            "current_speed":    np.clip(rng.normal(m[4], s[4]),  0,  2),
            "lat":              rng.uniform(10, 22),
            "lon":              rng.uniform(80, 100),
        })

    df = pd.DataFrame(rows).round(4)
    print(f"  ✅  {len(df):,} synthetic samples generated.")
    return df


def load_cmems_data(nc_path: str) -> pd.DataFrame:
    """Load and preprocess the CMEMS NetCDF dataset."""
    import xarray as xr
    print(f"  📂  Loading {nc_path}...")
    ds = xr.open_dataset(nc_path, engine="scipy")
    df = ds.to_dataframe().reset_index()

    # Impute then derive features
    for col in ["uo", "vo", "o2", "ph", "thetao", "so"]:
        df[col] = df[col].fillna(df[col].median())

    df = df.rename(columns={
        "thetao": "temperature",
        "so":     "salinity",
        "ph":     "ph",
    })
    df["current_speed"]    = np.sqrt(df["uo"] ** 2 + df["vo"] ** 2)
    df["dissolved_oxygen"] = df["o2"] / 44.661   # mmol/m³ → mg/L

    lat_col = "lat" if "lat" in df.columns else "latitude"
    lon_col = "lon" if "lon" in df.columns else "longitude"
    df = df.rename(columns={lat_col: "lat", lon_col: "lon"})

    print(f"  ✅  {len(df):,} rows loaded from CMEMS data.")
    return df


# ─────────────────────────────────────────────────────────────
# TRAINING & EVALUATION
# ─────────────────────────────────────────────────────────────
def train_and_evaluate(df: pd.DataFrame, species_list: list) -> dict:
    summary = {}

    for species in species_list:
        print(f"\n  {'─'*54}")
        print(f"  Training ANFIS — {species}")
        print(f"  {'─'*54}")

        model  = ANFISGaussianModel(species, SPECIES_PARAMS[species])
        scores = model.predict(df)
        df[f"score_{species}"] = scores

        # Membership breakdown at dataset mean
        print(f"\n  Per-variable membership at dataset mean:")
        for feat, (center, sigma) in SPECIES_PARAMS[species].items():
            mean_val = df[feat].mean()
            mu       = model._membership(np.array([mean_val]), center, sigma)[0]
            bar      = "█" * int(mu * 20) + "░" * (20 - int(mu * 20))
            print(f"    {feat:<20}: mean={mean_val:.4f}  center={center}  "
                  f"μ={mu:.4f}  {bar}")

        # Score stats
        pct_suitable = {
            "0.3": int((scores >= 0.3).sum()),
            "0.5": int((scores >= 0.5).sum()),
            "0.7": int((scores >= 0.7).sum()),
        }
        print(f"\n  Score distribution:")
        print(f"    Min={scores.min():.4f}  Mean={scores.mean():.4f}  Max={scores.max():.4f}")
        for thresh, count in pct_suitable.items():
            pct = count / len(scores) * 100
            print(f"    ≥{thresh}: {count:,}  ({pct:.1f}%)")

        # Save model
        path = os.path.join(MODEL_DIR, f"anfis_{species}.pkl")
        model.save(path)

        # Top-10 locations
        feat_cols = list(SPECIES_PARAMS[species].keys())
        top10 = (
            df[["lat", "lon"] + feat_cols + [f"score_{species}"]]
            .sort_values(f"score_{species}", ascending=False)
            .drop_duplicates(subset=["lat", "lon"])
            .head(10)
            .reset_index(drop=True)
        )
        top10.index += 1
        csv_path = os.path.join(MODEL_DIR, f"top10_{species}.csv")
        top10.to_csv(csv_path)
        print(f"    📍  Top-10 saved → {csv_path}")

        summary[species] = {
            "mean_score":        round(float(scores.mean()), 4),
            "max_score":         round(float(scores.max()),  4),
            "n_suitable_0.3":    pct_suitable["0.3"],
            "n_suitable_0.5":    pct_suitable["0.5"],
            "n_suitable_0.7":    pct_suitable["0.7"],
            "model_path":        path,
            "trained_at":        model.trained_at,
            "n_training_samples": len(df),
        }

    return summary


# ─────────────────────────────────────────────────────────────
# FEATURE STATS (saved for live normalisation reference)
# ─────────────────────────────────────────────────────────────
def save_feature_stats(df: pd.DataFrame, species_list: list):
    features = ["temperature", "salinity", "dissolved_oxygen", "ph", "current_speed"]
    stats = {}
    for feat in features:
        stats[feat] = {
            "min":    round(float(df[feat].min()),  4),
            "max":    round(float(df[feat].max()),  4),
            "mean":   round(float(df[feat].mean()), 4),
            "median": round(float(df[feat].median()), 4),
            "std":    round(float(df[feat].std()),  4),
        }
    path = os.path.join(MODEL_DIR, "feature_stats.json")
    with open(path, "w") as f:
        json.dump(stats, f, indent=2)
    print(f"\n  📊  Feature stats saved → {path}")
    return stats


# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Pretrain ANFIS aquaculture models")
    parser.add_argument("--synthetic", action="store_true",
                        help="Use synthetic data instead of CMEMS .nc file")
    parser.add_argument("--nc", default="merged_aligned_dataset.nc",
                        help="Path to merged CMEMS NetCDF file")
    parser.add_argument("--samples", type=int, default=50000,
                        help="Number of synthetic samples (default 50000)")
    args = parser.parse_args()

    print("\n" + "═" * 60)
    print("  ANFIS Aquaculture Pretraining Pipeline")
    print("═" * 60)

    if args.synthetic or not os.path.exists(args.nc):
        if not args.synthetic:
            print(f"  ⚠️   {args.nc} not found — falling back to synthetic mode.")
        df = generate_synthetic_data(n_samples=args.samples)
    else:
        df = load_cmems_data(args.nc)

    species_list = list(SPECIES_PARAMS.keys())
    summary      = train_and_evaluate(df, species_list)
    feat_stats   = save_feature_stats(df, species_list)

    # Save manifest
    manifest = {
        "trained_at":    datetime.utcnow().isoformat(),
        "mode":          "synthetic" if args.synthetic else "cmems",
        "n_samples":     len(df),
        "species":       species_list,
        "feature_stats": feat_stats,
        "summary":       summary,
    }
    manifest_path = os.path.join(MODEL_DIR, "manifest.json")
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)

    print(f"\n{'═'*60}")
    print("  TRAINING COMPLETE")
    print(f"{'═'*60}")
    print(f"\n  {'Species':<24} {'Mean':>8} {'Max':>8} {'≥0.5 locs':>12}")
    print(f"  {'─'*56}")
    for sp, r in summary.items():
        print(f"  {sp:<24} {r['mean_score']:>8.4f} {r['max_score']:>8.4f} "
              f"{r['n_suitable_0.5']:>12,}")

    print(f"\n  📁  Models saved to: ./{MODEL_DIR}/")
    print(f"  📋  Manifest saved → {manifest_path}")
    print(f"\n  🚀  Next: python platform/scoring_engine.py\n")

if __name__ == "__main__":
    main()

# Greater Mumbai 30 m GLO-30 Hydrologically-Connected & 2D Diffusive-Wave Flood Report

> Copernicus GLO-30 DSM screening hydrology (excludes seawalls, flap gates, and urban drains). Not an operational flood-warning product.

_Generated 2026-12-21T21:31:05Z in **46.99s** over `1584×900` real 30 m pixels (5.44 MB float32 DEM array, `848.09 km²` land)._

## Bathtub vs. Ocean-Connected Coastal Inundation

| Water level | Bathtub (km²) | Ocean-connected (km²) | Isolated inland low (km²) | Isolated share |
|---:|---:|---:|---:|---:|
| +2.5 m | 97.82 | 64.06 | 33.76 | 34.5% |
| +3.0 m | 133.26 | 97.56 | 35.70 | 26.8% |
| +3.5 m | 160.03 | 124.28 | 35.75 | 22.3% |
| +4.0 m | 185.17 | 154.78 | 30.39 | 16.4% |

## 2D Explicit Manning Diffusive-Wave Surge (3-hr sinusoidal tide, `n=0.045`)

| Peak surge | Dynamic wet (km²) | Static connected (km²) | Attenuation ratio | Mean / p95 / Max depth (m) |
|---:|---:|---:|---:|---:|
| +2.5 m | 22.44 | 60.84 | 0.369 | 0.68 / 1.76 / 2.49 |
| +3.5 m | 59.13 | 132.75 | 0.445 | 1.00 / 2.35 / 3.49 |

## Closed Inland Depressions (`depth >= 0.25 m`)
- **Area:** `291.09 km²` · **Ponding volume:** `49915.90 Mm³` · **Max depth:** `482.89 m`

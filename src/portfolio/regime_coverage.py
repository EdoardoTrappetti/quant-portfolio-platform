import pandas as pd

from pathlib import Path


# ============================================
# CONFIGURAZIONE
# ============================================

DATA_DIR = Path("data/processed")

RAW_DIR = Path("data/raw")

CLUSTERS_DIR = DATA_DIR / "regime_clusters"

OUTPUT_PATH = DATA_DIR / "regime_coverage.csv"


# ============================================
# IDENTIFICAZIONE AUTOMATICA MODELLI
# ============================================

if not CLUSTERS_DIR.exists():

    raise FileNotFoundError(
        f"Cartella non trovata: {CLUSTERS_DIR}"
    )


model_files = sorted(
    CLUSTERS_DIR.glob("*.csv")
)

if not model_files:

    raise RuntimeError(
        "Nessun modello trovato nella cartella "
        f"{CLUSTERS_DIR}"
    )


print("\nMODELLI IDENTIFICATI AUTOMATICAMENTE:")

for model_file in model_files:

    print(model_file.stem)


print("\nNUMERO TOTALE MODELLI:")
print(len(model_files))


# ============================================
# CARICAMENTO RENDIMENTI
# ============================================

returns = pd.read_csv(
    RAW_DIR / "market_returns_common.csv",
    index_col=0,
    parse_dates=True
)

returns = returns.sort_index()

if returns.empty:

    raise RuntimeError(
        "Il dataset dei rendimenti è vuoto."
    )


returns["Month"] = returns.index.to_period("M")


print("\nPERIODO FINANZIARIO:")
print(returns.index.min())
print(returns.index.max())

print("\nOSSERVAZIONI GIORNALIERE:")
print(len(returns))


# ============================================
# ANALISI COPERTURA REGIMI
# ============================================

coverage_summary = []


for model_file in model_files:

    # Nome del modello ricavato dal file
    model_name = model_file.stem

    print("\n" + "=" * 50)
    print(f"MODELLO: {model_name}")
    print("=" * 50)

    # ========================================
    # CARICAMENTO CLUSTER
    # ========================================

    clusters = pd.read_csv(
        model_file,
        index_col=0,
        parse_dates=True
    )

    clusters = clusters.sort_index()

    if clusters.empty:

        print("\nATTENZIONE: dataset cluster vuoto.")
        continue

    if "Regime" not in clusters.columns:

        print(
            "\nATTENZIONE: colonna 'Regime' "
            "non trovata."
        )

        continue

    clusters["Month"] = clusters.index.to_period("M")

    # ========================================
    # ASSOCIAZIONE RENDIMENTI / REGIMI
    # ========================================

    merged = returns.merge(
        clusters[["Month", "Regime"]],
        on="Month",
        how="inner",
        validate="many_to_one"
    )

    # ========================================
    # CONTEGGIO OSSERVAZIONI
    # ========================================

    daily_counts = merged.groupby(
        "Regime"
    ).size()

    monthly_counts = merged.groupby(
        "Regime"
    )["Month"].nunique()

    print("\nOSSERVAZIONI GIORNALIERE:")
    print(daily_counts)

    print("\nMESI DISPONIBILI:")
    print(monthly_counts)

    print("\nOSSERVAZIONI TOTALI ASSOCIATE:")
    print(len(merged))

    # ========================================
    # RIEPILOGO
    # ========================================

    regimes = sorted(
        clusters["Regime"].dropna().unique()
    )

    for regime in regimes:

        coverage_summary.append(
            {
                "Model": model_name,
                "Regime": regime,
                "Daily_Observations": int(
                    daily_counts.get(regime, 0)
                ),
                "Months": int(
                    monthly_counts.get(regime, 0)
                )
            }
        )


# ============================================
# DATAFRAME RIEPILOGATIVO
# ============================================

coverage_df = pd.DataFrame(
    coverage_summary,
    columns=[
        "Model",
        "Regime",
        "Daily_Observations",
        "Months"
    ]
)


print("\n" + "=" * 60)
print("RIEPILOGO COPERTURA REGIMI")
print("=" * 60)

print(
    coverage_df.to_string(
        index=False
    )
)


# ============================================
# SALVATAGGIO
# ============================================

DATA_DIR.mkdir(
    parents=True,
    exist_ok=True
)

coverage_df.to_csv(
    OUTPUT_PATH,
    index=False
)

print(
    f"\nCopertura regimi salvata in: {OUTPUT_PATH}"
)

print("\nREGIME COVERAGE COMPLETATO!")
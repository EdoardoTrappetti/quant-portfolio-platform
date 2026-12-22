import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

from pathlib import Path

from sklearn.preprocessing import StandardScaler
from sklearn.decomposition import PCA
from sklearn.cluster import KMeans
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis


# ============================================
# CONFIGURAZIONE
# ============================================

DATA_DIR = Path("data/processed")

N_COMPONENTS = 6

N_CLUSTERS_LIST = [2, 3, 4, 5]

RANDOM_STATE = 42


# ============================================
# DIRECTORY OUTPUT
# ============================================

PROB_DIR = DATA_DIR / "regime_probabilities"

CLUSTER_DIR = DATA_DIR / "regime_clusters"

PROB_DIR.mkdir(
    parents=True,
    exist_ok=True
)

CLUSTER_DIR.mkdir(
    parents=True,
    exist_ok=True
)


# ============================================
# CARICAMENTO DATASET MACROECONOMICO
# ============================================

macro_data = pd.read_csv(
    DATA_DIR / "macro_features_complete.csv",
    index_col=0,
    parse_dates=True
)

macro_data = macro_data.sort_index()

# Controlli preliminari
if macro_data.empty:
    raise ValueError("Il dataset macroeconomico è vuoto.")

if macro_data.isna().any().any():
    raise ValueError(
        "Il dataset contiene valori mancanti."
    )

if not macro_data.index.is_unique:
    raise ValueError(
        "Il dataset contiene date duplicate."
    )

print("\nMACRO DATASET:")
print(macro_data.shape)

print("\nPERIODO DISPONIBILE:")
print(macro_data.index.min())
print(macro_data.index.max())

print("\nVARIABILI MACROECONOMICHE:")
print(macro_data.columns.tolist())


# ============================================
# STANDARDIZZAZIONE
# ============================================

scaler = StandardScaler()

macro_scaled_array = scaler.fit_transform(
    macro_data
)

macro_scaled = pd.DataFrame(
    macro_scaled_array,
    index=macro_data.index,
    columns=macro_data.columns
)


# ============================================
# CONTROLLI STANDARDIZZAZIONE
# ============================================

print("\nMEDIA VARIABILI STANDARDIZZATE:")
print(
    macro_scaled.mean().round(4)
)

print("\nDEVIAZIONE STANDARD:")
print(
    macro_scaled.std(ddof=0).round(4)
)


# ============================================
# PRINCIPAL COMPONENT ANALYSIS
# ============================================

pca = PCA(
    n_components=N_COMPONENTS
)

pca_array = pca.fit_transform(
    macro_scaled
)


# ============================================
# DATAFRAME PCA
# ============================================

pc_columns = [
    f"PC{i + 1}"
    for i in range(N_COMPONENTS)
]

pca_features = pd.DataFrame(
    pca_array,
    index=macro_scaled.index,
    columns=pc_columns
)


# ============================================
# RISULTATI PCA
# ============================================

print("\nPCA DATASET:")
print(pca_features.shape)

print("\nVARIANZA SPIEGATA:")
print(
    pca.explained_variance_ratio_
)

print("\nVARIANZA SPIEGATA CUMULATA:")
print(
    np.cumsum(
        pca.explained_variance_ratio_
    )
)


# ============================================
# PCA EXPLAINED VARIANCE
# ============================================

pca_full = PCA()

pca_full.fit(
    macro_scaled
)

cumulative_variance = np.cumsum(
    pca_full.explained_variance_ratio_
)

plt.figure(figsize=(9, 5))

plt.plot(
    range(1, len(cumulative_variance) + 1),
    cumulative_variance,
    marker="o"
)

plt.axhline(
    y=0.80,
    color="red",
    linestyle="--",
    label="80% Explained Variance"
)

plt.xlabel(
    "Number of Principal Components"
)

plt.ylabel(
    "Cumulative Explained Variance"
)

plt.title(
    "PCA - Cumulative Explained Variance"
)

plt.xticks(
    range(1, len(cumulative_variance) + 1)
)

plt.legend()

plt.grid(alpha=0.3)

plt.tight_layout()

plt.show()


# ============================================
# FEATURE SETS
# ============================================

feature_sets = {
    "RAW": macro_scaled,
    "PCA": pca_features
}


# ============================================
# K-MEANS - ELBOW METHOD
# ============================================

kmeans_results = {}

for feature_name, X in feature_sets.items():

    print(f"\nK-MEANS - {feature_name}")

    inertia_values = []

    for k in N_CLUSTERS_LIST:

        kmeans = KMeans(
            n_clusters=k,
            random_state=RANDOM_STATE,
            n_init=10
        )

        kmeans.fit(X)

        inertia_values.append(
            kmeans.inertia_
        )

        print(
            f"K = {k} | "
            f"Inertia = {kmeans.inertia_:.4f}"
        )

    kmeans_results[feature_name] = inertia_values


# ============================================
# ELBOW METHOD - GRAFICO
# ============================================

plt.figure(figsize=(9, 5))

for feature_name, inertia_values in kmeans_results.items():

    plt.plot(
        N_CLUSTERS_LIST,
        inertia_values,
        marker="o",
        label=feature_name
    )

plt.xlabel(
    "Number of Clusters (K)"
)

plt.ylabel(
    "Inertia (WCSS)"
)

plt.title(
    "K-Means - Elbow Method"
)

plt.xticks(
    N_CLUSTERS_LIST
)

plt.legend()

plt.grid(alpha=0.3)

plt.tight_layout()

plt.show()


# ============================================
# K-MEANS + LDA
# ============================================

regime_probabilities = {}

regime_clusters = {}

cluster_summary = []

current_regime_summary = []

for feature_name, X in feature_sets.items():

    for k in N_CLUSTERS_LIST:

        model_name = f"{feature_name}_K{k}"

        print("\n" + "=" * 50)
        print(f"MODELLO: {model_name}")
        print("=" * 50)

        # ====================================
        # K-MEANS
        # ====================================

        kmeans = KMeans(
            n_clusters=k,
            random_state=RANDOM_STATE,
            n_init=10
        )

        clusters = kmeans.fit_predict(
            X
        )

        # ====================================
        # DATAFRAME CLUSTER STORICI
        # ====================================

        cluster_df = pd.DataFrame(
            {
                "Regime": clusters
            },
            index=X.index
        )

        cluster_df.index.name = "Date"

        regime_clusters[model_name] = cluster_df

        # ====================================
        # DISTRIBUZIONE CLUSTER
        # ====================================

        cluster_distribution = (
            cluster_df["Regime"]
            .value_counts()
            .sort_index()
        )

        cluster_percentage = (
            cluster_distribution
            / len(cluster_df)
            * 100
        )

        print("\nDISTRIBUZIONE CLUSTER:")

        for regime in cluster_distribution.index:

            n_months = int(
                cluster_distribution.loc[regime]
            )

            percentage = float(
                cluster_percentage.loc[regime]
            )

            print(
                f"Regime {regime}: "
                f"{n_months} mesi "
                f"({percentage:.2f}%)"
            )

            cluster_summary.append(
                {
                    "Model": model_name,
                    "Feature_Set": feature_name,
                    "K": k,
                    "Regime": int(regime),
                    "Months": n_months,
                    "Percentage": percentage
                }
            )

        # ====================================
        # LINEAR DISCRIMINANT ANALYSIS
        # ====================================

        lda = LinearDiscriminantAnalysis()

        lda.fit(
            X,
            clusters
        )

        # ====================================
        # PROBABILITÀ STORICHE
        # ====================================

        probabilities_array = lda.predict_proba(
            X
        )

        regime_columns = [
            f"Regime_{i}"
            for i in lda.classes_
        ]

        probs_df = pd.DataFrame(
            probabilities_array,
            index=X.index,
            columns=regime_columns
        )

        probs_df.index.name = "Date"

        regime_probabilities[model_name] = probs_df

        # ====================================
        # CONTROLLI PROBABILITÀ
        # ====================================

        assert np.allclose(
            probs_df.sum(axis=1).to_numpy(),
            1.0
        ), (
            f"Errore nella somma delle probabilità: "
            f"{model_name}"
        )

        print("\nDIMENSIONI PROBABILITÀ:")
        print(probs_df.shape)

        print("\nULTIME PROBABILITÀ:")
        print(probs_df.tail())

        # ====================================
        # REGIME ATTUALE
        # ====================================

        latest_features = X.iloc[[-1]]

        latest_date = latest_features.index[0]

        latest_probabilities = lda.predict_proba(
            latest_features
        )[0]

        latest_probs_series = pd.Series(
            latest_probabilities,
            index=regime_columns
        )

        # Regime con probabilità maggiore
        most_likely_regime = int(
            lda.classes_[
                np.argmax(latest_probabilities)
            ]
        )

        print("\nULTIMA OSSERVAZIONE MACRO:")
        print(latest_date)

        print("\nPROBABILITÀ REGIME ATTUALE:")
        print(
            latest_probs_series.round(4)
        )

        print("\nREGIME PIÙ PROBABILE:")
        print(most_likely_regime)

        # ====================================
        # RIEPILOGO REGIME ATTUALE
        # ====================================

        current_regime_row = {
            "Model": model_name,
            "Feature_Set": feature_name,
            "K": k,
            "Date": latest_date,
            "Most_Likely_Regime": most_likely_regime,
            "Max_Probability": float(
                np.max(latest_probabilities)
            )
        }

        for column, probability in zip(
            regime_columns,
            latest_probabilities
        ):
            current_regime_row[column] = float(
                probability
            )

        current_regime_summary.append(
            current_regime_row
        )


# ============================================
# SALVATAGGIO PROBABILITÀ STORICHE
# ============================================

for model_name, probs in regime_probabilities.items():

    output_path = (
        PROB_DIR / f"{model_name}.csv"
    )

    probs.to_csv(
        output_path,
        index=True
    )

print("\nProbabilità storiche salvate correttamente!")


# ============================================
# SALVATAGGIO CLUSTER STORICI
# ============================================

for model_name, clusters in regime_clusters.items():

    output_path = (
        CLUSTER_DIR / f"{model_name}.csv"
    )

    clusters.to_csv(
        output_path,
        index=True
    )

print("\nCluster storici salvati correttamente!")


# ============================================
# RIEPILOGO DISTRIBUZIONE CLUSTER
# ============================================

cluster_summary_df = pd.DataFrame(
    cluster_summary
)

cluster_summary_df = cluster_summary_df.sort_values(
    by=[
        "Feature_Set",
        "K",
        "Regime"
    ]
)

print("\nRIEPILOGO DISTRIBUZIONE CLUSTER:")

print(
    cluster_summary_df.to_string(index=False)
)


# ============================================
# SALVATAGGIO RIEPILOGO CLUSTER
# ============================================

summary_path = (
    DATA_DIR / "cluster_summary.csv"
)

cluster_summary_df.to_csv(
    summary_path,
    index=False
)

print(
    f"\nRiepilogo cluster salvato in: {summary_path}"
)


# ============================================
# RIEPILOGO REGIMI ATTUALI
# ============================================

current_regime_df = pd.DataFrame(
    current_regime_summary
)

current_regime_df = current_regime_df.sort_values(
    by=[
        "Feature_Set",
        "K"
    ]
)

print("\n" + "=" * 60)
print("RIEPILOGO REGIMI ATTUALI")
print("=" * 60)

print(
    current_regime_df.to_string(
        index=False
    )
)


# ============================================
# SALVATAGGIO REGIMI ATTUALI
# ============================================

current_regime_path = (
    DATA_DIR / "current_regime_probabilities.csv"
)

current_regime_df.to_csv(
    current_regime_path,
    index=False
)

print(
    "\nProbabilità attuali salvate in: "
    f"{current_regime_path}"
)

print("\nREGIME MODEL COMPLETATO!")
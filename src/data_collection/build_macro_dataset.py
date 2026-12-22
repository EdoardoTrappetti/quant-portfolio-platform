import pandas as pd
from pathlib import Path


# ============================================
# CONFIGURAZIONE
# ============================================

RAW_DIR = Path("data/raw")
PROCESSED_DIR = Path("data/processed")

PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

START_DATE = "2000-01-01"


# ============================================
# CARICAMENTO DATASET
# ============================================

macro_fred = pd.read_csv(
    RAW_DIR / "macro_fred.csv",
    index_col=0,
    parse_dates=True
)

gpr = pd.read_csv(
    RAW_DIR / "gpr.csv",
    index_col=0,
    parse_dates=True
)

gscpi = pd.read_csv(
    RAW_DIR / "gscpi.csv",
    index_col=0,
    parse_dates=True
)

wui = pd.read_csv(
    RAW_DIR / "wui.csv",
    index_col=0,
    parse_dates=True
)

wupi = pd.read_csv(
    RAW_DIR / "wupi.csv",
    index_col=0,
    parse_dates=True
)


# ============================================
# CONTROLLO DATASET ORIGINALI
# ============================================

datasets = {
    "FRED": macro_fred,
    "GPR": gpr,
    "GSCPI": gscpi,
    "WUI": wui,
    "WUPI": wupi
}

for name, df in datasets.items():

    print(f"\n{name}")

    print("Dimensioni:", df.shape)
    print("Colonne:", df.columns.tolist())
    print("Prima osservazione:", df.index.min())
    print("Ultima osservazione:", df.index.max())


# ============================================
# CONVERSIONE ALLA FREQUENZA MENSILE
# ============================================

# Variabili FRED

macro_monthly = pd.DataFrame()

# Prezzi energetici: ultima osservazione del mese
macro_monthly["WTI"] = (
    macro_fred["WTI"].resample("ME").last()
)

macro_monthly["GAS"] = (
    macro_fred["GAS"].resample("ME").last()
)

# CPI energetico
macro_monthly["ENERGY_CPI"] = (
    macro_fred["ENERGY_CPI"].resample("ME").last()
)

# Financial Stress Index: media mensile
macro_monthly["FIN_STRESS"] = (
    macro_fred["FIN_STRESS"].resample("ME").mean()
)

# Bank Lending Standards: frequenza trimestrale
macro_monthly["BANK_LENDING"] = (
    macro_fred["BANK_LENDING"]
    .resample("ME")
    .last()
    .ffill()
)


# ============================================
# ALTRE VARIABILI MACROECONOMICHE
# ============================================

# Geopolitical Risk Index
gpr_monthly = gpr.resample("ME").last()

# Global Supply Chain Pressure Index
gscpi_monthly = gscpi.resample("ME").last()

# World Uncertainty Index
wui_monthly = (
    wui.resample("ME")
    .last()
    .ffill()
)

# World Pandemic Uncertainty Index
wupi_monthly = (
    wupi.resample("ME")
    .last()
    .ffill()
)


# ============================================
# UNIONE DATASET
# ============================================

macro_dataset = pd.concat(
    [
        macro_monthly,
        gpr_monthly,
        gscpi_monthly,
        wui_monthly,
        wupi_monthly
    ],
    axis=1
)

macro_dataset = macro_dataset.sort_index()

macro_dataset = macro_dataset.loc[START_DATE:]


# ============================================
# MACROECONOMIC FEATURE ENGINEERING
# ============================================

macro_features = macro_dataset.copy()

# Variabili da trasformare
mom_variables = [
    "WTI",
    "GAS",
    "ENERGY_CPI"
]

# Trasformazioni percentuali mensili
for variable in mom_variables:

    macro_features[f"{variable}_MOM"] = (
        macro_features[variable]
        .pct_change(fill_method=None) * 100
    )

# Rimuoviamo le variabili originali trasformate
macro_features = macro_features.drop(
    columns=mom_variables
)


# ============================================
# ORDINE DELLE VARIABILI
# ============================================

feature_columns = [
    "WTI_MOM",
    "GAS_MOM",
    "ENERGY_CPI_MOM",
    "FIN_STRESS",
    "BANK_LENDING",
    "WUI",
    "WUPI",
    "GPR",
    "GSCPI"
]

macro_features = macro_features[feature_columns]


# ============================================
# CONTROLLO DATASET FINALE
# ============================================

print("\nMACRO FEATURES:")
print(macro_features.tail())

print("\nDIMENSIONI:")
print(macro_features.shape)

print("\nCOLONNE:")
print(macro_features.columns.tolist())

print("\nVALORI MANCANTI:")
print(macro_features.isna().sum())

print("\nSTATISTICHE DESCRITTIVE:")
print(macro_features.describe())


# ============================================
# SALVATAGGIO DATASET
# ============================================

output_path = PROCESSED_DIR / "macro_features.csv"

macro_features.to_csv(
    output_path,
    index=True
)

print(f"\nDataset salvato in: {output_path}")

# ============================================
# MISSING VALUES ANALYSIS
# ============================================

print("\nPERCENTUALE VALORI MANCANTI:")

missing_percentage = (
    macro_features.isna().mean() * 100
)

print(missing_percentage.round(2))

print("\nMESI CON ALMENO UN VALORE MANCANTE:")

missing_months = macro_features[
    macro_features.isna().any(axis=1)
]

print(missing_months.head(15))

print("\nNUMERO MESI INCOMPLETI:")
print(len(missing_months))

# ============================================
# COMPLETE OBSERVATIONS
# ============================================

complete_months = macro_features.dropna()

print("\nPRIMA OSSERVAZIONE COMPLETA:")
print(complete_months.index.min())

print("\nULTIMA OSSERVAZIONE COMPLETA:")
print(complete_months.index.max())

print("\nDIMENSIONI DATASET COMPLETO:")
print(complete_months.shape)

# ============================================
# CLEAN MACRO DATASET
# ============================================

# Rimuoviamo le osservazioni incomplete
macro_complete = macro_features.dropna().copy()

# Verifica finale
print("\nCLEAN MACRO DATASET:")

print(macro_complete.tail())

print("\nDIMENSIONI:")
print(macro_complete.shape)

print("\nVALORI MANCANTI:")
print(macro_complete.isna().sum())

# ============================================
# SALVATAGGIO
# ============================================

output_path = PROCESSED_DIR / "macro_features_complete.csv"

macro_complete.to_csv(output_path)

print(f"\nDataset completo salvato in: {output_path}")
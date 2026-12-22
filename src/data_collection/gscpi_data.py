import pandas as pd
import requests

from io import BytesIO

# ==========================================
# CONFIGURAZIONE
# ==========================================

url = "https://www.newyorkfed.org/medialibrary/research/interactives/gscpi/downloads/gscpi_data.xlsx"

# ==========================================
# DOWNLOAD
# ==========================================

response = requests.get(url, timeout=30)

print("Status Code:", response.status_code)

response.raise_for_status()

# ==========================================
# LETTURA EXCEL
# ==========================================

excel_file = BytesIO(response.content)

gscpi_raw = pd.read_excel(
    excel_file,
    sheet_name="GSCPI Monthly Data"
)

# ==========================================
# PULIZIA DEL DATASET
# ==========================================

# Selezioniamo soltanto le colonne necessarie
gscpi_df = gscpi_raw[["Date", "GSCPI"]].copy()

# Convertiamo le date
gscpi_df["Date"] = pd.to_datetime(
    gscpi_df["Date"],
    errors="coerce"
)

# Convertiamo i valori dell'indice in numeri
gscpi_df["GSCPI"] = pd.to_numeric(
    gscpi_df["GSCPI"],
    errors="coerce"
)

# Eliminiamo le righe prive di date o valori validi
gscpi_df = gscpi_df.dropna(subset=["Date", "GSCPI"])

# Impostiamo la data come indice
gscpi_df = gscpi_df.set_index("Date")

# Manteniamo le osservazioni dal 2000
gscpi_df = gscpi_df.loc["2000-01-01":]

# Ordiniamo cronologicamente
gscpi_df = gscpi_df.sort_index()

# ==========================================
# RISULTATI
# ==========================================

print("\nGSCPI DATA:")
print(gscpi_df.tail())

print("\nDIMENSIONI:")
print(gscpi_df.shape)

print("\nVALORI MANCANTI:")
print(gscpi_df.isna().sum())

print("\nPRIMA OSSERVAZIONE:")
print(gscpi_df.index.min())

print("\nULTIMA OSSERVAZIONE:")
print(gscpi_df.index.max())

# ==========================================
# ESPLORAZIONE DEL DATASET
# ==========================================

print("\nPRIME OSSERVAZIONI:")
print(gscpi_raw.head())

print("\nCOLONNE DISPONIBILI:")
print(gscpi_raw.columns.tolist())

print("\nDIMENSIONI:")
print(gscpi_raw.shape)

print("\nFOGLI EXCEL DISPONIBILI:")

excel_sheets = pd.ExcelFile(BytesIO(response.content))

print(excel_sheets.sheet_names)

from pathlib import Path

output_dir = Path("data/raw")
output_dir.mkdir(parents=True, exist_ok=True)

gscpi_df.to_csv(output_dir / "gscpi.csv", index=True)

print("GSCPI salvato correttamente!")
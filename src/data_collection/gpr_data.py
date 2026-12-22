import pandas as pd
import requests
from io import BytesIO

# ==========================================
# CONFIGURAZIONE
# ==========================================

url = "https://www.matteoiacoviello.com/gpr_files/data_gpr_export.xls"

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

gpr_raw = pd.read_excel(excel_file)

# ==========================================
# ESPLORAZIONE DEL DATASET
# ==========================================

print("\nPRIME OSSERVAZIONI:")
print(gpr_raw.head())

print("\nCOLONNE DISPONIBILI:")
print(gpr_raw.columns.tolist())

print("\nDIMENSIONI:")
print(gpr_raw.shape)

# ==========================================
# ESTRAZIONE GPR
# ==========================================

gpr_df = gpr_raw[["month", "GPR"]].copy()

gpr_df["month"] = pd.to_datetime(gpr_df["month"])

gpr_df = gpr_df.set_index("month")

gpr_df = gpr_df.loc["2000-01-01":]

gpr_df = gpr_df.sort_index()

print("\nGPR DATA:")
print(gpr_df.tail())

print("\nDIMENSIONI:")
print(gpr_df.shape)

print("\nVALORI MANCANTI:")
print(gpr_df.isna().sum())

from pathlib import Path

output_dir = Path("data/raw")
output_dir.mkdir(parents=True, exist_ok=True)

gpr_df.to_csv(output_dir / "gpr.csv", index=True)

print("GPR salvato correttamente!")
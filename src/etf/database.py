import sqlite3
from pathlib import Path


# =====================================================
# PATHS
# =====================================================

BASE_DIR = Path(__file__).resolve().parents[2]

DATABASE_DIR = BASE_DIR / "data" / "etf"

DATABASE_PATH = DATABASE_DIR / "etf_database.sqlite"

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


# =====================================================
# DATABASE CONNECTION
# =====================================================

def get_connection():

    DATABASE_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    conn = sqlite3.connect(DATABASE_PATH)

    conn.execute("PRAGMA foreign_keys = ON")

    return conn


# =====================================================
# DATABASE INITIALIZATION
# =====================================================

def initialize_database():

    print("\n" + "=" * 60)
    print("INIZIALIZZAZIONE DATABASE ETF")
    print("=" * 60)

    with get_connection() as conn:

        schema = SCHEMA_PATH.read_text(
            encoding="utf-8"
        )

        conn.executescript(schema)

        conn.commit()

    print("\nDatabase creato correttamente.")
    print(f"Percorso: {DATABASE_PATH}")


# =====================================================
# DATABASE VERIFICATION
# =====================================================

def verify_database():

    with get_connection() as conn:

        cursor = conn.cursor()

        cursor.execute("""
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
              AND name NOT LIKE 'sqlite_%'
            ORDER BY name
        """)

        tables = cursor.fetchall()

    print("\nTABELLE PRESENTI:")

    for table in tables:
        print(f"- {table[0]}")

    print(f"\nNumero tabelle: {len(tables)}")


# =====================================================
# MAIN
# =====================================================

if __name__ == "__main__":

    initialize_database()

    verify_database()

    print("\nDATABASE ETF PRONTO!")
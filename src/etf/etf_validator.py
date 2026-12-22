import re
import pandas as pd


REQUIRED_COLUMNS = [
    "isin",
    "fund_name",
    "ticker",
    "exchange",
    "trading_currency"
]


# =====================================================
# ISIN VALIDATION
# =====================================================

def validate_isin(isin):

    if not isinstance(isin, str):
        return False

    isin = isin.strip().upper()

    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin):
        return False

    expanded = ""

    for character in isin:

        if character.isdigit():
            expanded += character
        else:
            expanded += str(ord(character) - ord("A") + 10)

    total = 0

    for i, digit in enumerate(reversed(expanded)):

        number = int(digit)

        if i % 2 == 1:
            number *= 2

            if number > 9:
                number -= 9

        total += number

    return total % 10 == 0


# =====================================================
# CURRENCY VALIDATION
# =====================================================

def validate_currency(currency):

    if pd.isna(currency):
        return True

    return bool(
        re.fullmatch(
            r"[A-Z]{3}",
            str(currency).strip().upper()
        )
    )


# =====================================================
# ETF DATAFRAME VALIDATION
# =====================================================

def validate_etf_dataframe(df):

    errors = []

    missing_columns = [
        column
        for column in REQUIRED_COLUMNS
        if column not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"Colonne obbligatorie mancanti: {missing_columns}"
        )

    for index, row in df.iterrows():

        row_number = index + 2

        isin = row.get("isin")

        if not validate_isin(isin):

            errors.append({
                "row": row_number,
                "isin": isin,
                "error": "ISIN non valido"
            })

        for column in REQUIRED_COLUMNS:

            if pd.isna(row[column]) or not str(row[column]).strip():

                errors.append({
                    "row": row_number,
                    "isin": isin,
                    "error": f"Campo obbligatorio mancante: {column}"
                })

        for currency_column in [
            "fund_currency",
            "trading_currency"
        ]:

            if currency_column in df.columns:

                if not validate_currency(row[currency_column]):

                    errors.append({
                        "row": row_number,
                        "isin": isin,
                        "error": f"Valuta non valida: {currency_column}"
                    })

        if "ucits" in df.columns:

            value = row["ucits"]

            if pd.notna(value) and str(value).strip() not in [
                "0", "1", "0.0", "1.0"
            ]:

                errors.append({
                    "row": row_number,
                    "isin": isin,
                    "error": "UCITS deve essere 0 oppure 1"
                })

    duplicate_columns = [
        "isin",
        "ticker",
        "exchange",
        "trading_currency"
    ]

    duplicates = df.duplicated(
        subset=duplicate_columns,
        keep=False
    )

    for index in df.index[duplicates]:

        errors.append({
            "row": index + 2,
            "isin": df.loc[index, "isin"],
            "error": "Listing duplicato nel CSV"
        })

    return pd.DataFrame(
        errors,
        columns=["row", "isin", "error"]
    )
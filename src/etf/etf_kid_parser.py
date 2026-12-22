"""Extract explicitly labelled percentages from PRIIPs KIDs."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from io import BytesIO

ISIN_FORMAT = r"[A-Z]{2}[A-Z0-9]{9}[0-9]"
MONTHS = {
    name: number
    for names in (
        "january february march april may june july august september october november december",
        "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre",
    )
    for number, name in enumerate(names.split(), 1)
}
DATE_LABEL = re.compile(
    r"(?:this document is dated|(?:il presente|questo) documento è datato)"
    r"\s+(\d{1,2})\s+([a-z]+)\s+(\d{4})\b",
)
ANNUAL_RATE = re.compile(
    r"(?<![\d.,+\-])([+-]?\d+(?:[.,]\d+)?)\s*%\s*"
    r"(?:of the value of your investment per year|"
    r"del valore (?:del vostro investimento|dell['’]investimento) all['’]anno)\b",
)
MANAGEMENT = r"(?:management fees and|commissioni di gestione e(?:\s+altri)?|costi di gestione e)"
TRANSACTIONS = r"(?:transaction costs|costi di transazione)"


class KIDParseError(ValueError):
    """The document cannot be interpreted with sufficient confidence."""


@dataclass(frozen=True)
class KIDCosts:
    document_date: str
    ongoing_percent: Decimal
    transaction_percent: Decimal | None


def _row_rate(lines, label):
    values = []
    for line in lines:
        if re.match(label + r"\s{2,}", line):
            flat = " ".join(line.split())
            matches = ANNUAL_RATE.findall(flat)
            if len(matches) != 1:
                return None
            values.append(Decimal(matches[0].replace(",", ".")))
    if len(values) != 1 or abs(values[0]) > 100:
        return None
    return values[0]


def _column_rate(lines,label):
    """Handle split left-column labels and a rate on the preceding table line."""
    management=label==MANAGEMENT;found=[]
    for i,line in enumerate(lines):
        start=(re.match(r'(?:commissioni\s+di\b|management\s+fees\b|costi\s+di\s+gestione\b)',line) if management else re.match(TRANSACTIONS+r'\b',line))
        if not start:continue
        block=[]
        if not management and i and re.match(r'[+\-]?\d+[.,]?\d*\s*%',lines[i-1]) and ANNUAL_RATE.search(' '.join(lines[i-1].split())):block.append(lines[i-1])
        for j in range(i,min(i+8,len(lines))):
            value=lines[j]
            if management and j>i and ANNUAL_RATE.search(' '.join(value.split())):
                following=next((v for v in lines[j+1:] if v.strip()),'')
                if re.match(TRANSACTIONS+r'\b',following):break
            if j>i and re.match(r'(?:'+TRANSACTIONS+r'|commissioni\s+di\s+performance|performance\s+fees|oneri accessori|incidental costs)',value):break
            trial=' '.join(' '.join(v.split()) for v in block+[value])
            if len(ANNUAL_RATE.findall(trial))>1:break
            block.append(value)
        text=' '.join(' '.join(v.split()) for v in block)
        if management and not (('gestione' in text and 'amministrativ' in text) or ('management' in text and ('administrative' in text or 'operating' in text))):continue
        matches=ANNUAL_RATE.findall(text)
        if len(matches)==1:found.append(Decimal(matches[0].replace(',','.')))
    if len(found)!=1 or abs(found[0])>100:return None
    return found[0]


def _document_date(first):
    candidates=[]
    for day,month,year in DATE_LABEL.findall(first):
        try:candidates.append(date(int(year),MONTHS[month],int(day)).isoformat())
        except (KeyError,ValueError) as exc:raise KIDParseError('Invalid document date') from exc
    labels=(r"(?:documento(?: contenente le informazioni chiave)?|key information document) (?:è datato|is dated)",
        r"data di produzione del documento contenente le informazioni chiave\s*:",
        r"informazioni fondamentali sono precise a far data il",
        r"this key information is accurate as at",r"data del documento o",r"date of document or latest revision\s*:")
    for label in labels:
        for day,month,year in re.findall(label+r'\s*(\d{1,2})[/.](\d{1,2})[/.](\d{4})',first):
            try:candidates.append(date(int(year),int(month),int(day)).isoformat())
            except ValueError as exc:raise KIDParseError('Invalid document date') from exc
    if len(set(candidates))!=1:raise KIDParseError('Missing or ambiguous document date')
    return candidates[0]


def parse_kid_text(pages, isin):
    if not pages:
        raise KIDParseError("Empty PDF")
    pages=[unicodedata.normalize("NFKC",page) for page in pages]
    first = " ".join(pages[0].lower().split())
    header_lines=pages[0].lower().splitlines()[:25]
    if not any(re.fullmatch(r"(?:key information document|documento contenente le informazioni chiave)",
                           " ".join(" ".join(header_lines[i:i+span]).split()))
               for i in range(len(header_lines)) for span in (1,2,3)):
        raise KIDParseError("PRIIPs KID heading not found")
    isins = set(re.findall(r"\bisin\s*:?\s*(" + ISIN_FORMAT + r")\b", first.upper(), re.I))
    if not isins:
        isins=set(re.findall(r"\b"+ISIN_FORMAT+r"\b",pages[0].upper()))
    if {item.upper() for item in isins} != {isin}:
        raise KIDParseError("The ISIN in the document does not uniquely match the requested ISIN")
    document_date = _document_date(first)

    lines = [line.strip().lower() for page in pages for line in page.splitlines()]
    ongoing = _row_rate(lines, MANAGEMENT)
    if ongoing is None:ongoing=_column_rate(lines,MANAGEMENT)
    if ongoing is None or ongoing < 0:
        raise KIDParseError("Annual management and administrative cost is missing or ambiguous")
    transaction=_row_rate(lines,TRANSACTIONS)
    if transaction is None:transaction=_column_rate(lines,TRANSACTIONS)
    return KIDCosts(document_date, ongoing, transaction)


def parse_kid_pdf(pdf, isin):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(BytesIO(pdf))
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 12:
            raise KIDParseError("Unexpected or encrypted PDF")
        pages = [page.extract_text(extraction_mode="layout") for page in reader.pages]
    except (PdfReadError, ValueError, TypeError, KeyError, RecursionError) as exc:
        if isinstance(exc, KIDParseError):
            raise
        raise KIDParseError("Unable to read the PDF text") from exc
    return parse_kid_text(pages, isin)

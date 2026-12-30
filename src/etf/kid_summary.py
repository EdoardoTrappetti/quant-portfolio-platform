"""Conservative, source-bound PRIIPs risk and holding-period summaries."""
from decimal import Decimal
from functools import lru_cache
import copy
import hashlib
from io import BytesIO
from pathlib import Path
import re
import unicodedata
from .etf_kid_parser import parse_kid_pdf

SRI = re.compile(r'(?:abbiamo classificato questo (?:prodotto|fondo) (?:al livello|nella classe)|(?:questo prodotto è classificato|il prodotto è stato classificato) (?:al livello|nella classe)|we have classified this product as)\s+([1-7])\s+(?:su|out of)\s+7',re.I)
PERIOD = re.compile(r'(?:periodo (?:di detenzione|di investimento|d[’\']investimento) (?:raccomandato|consigliato)|recommended holding period)\s*:?\s*(\d+(?:[,.]\d+)?)\s*(ann[oi]|years?|mes[ei]|months?|giorn[oi]|days?)\b',re.I)


def parse_summary_text(pages):
    """Use explicit sentences only; never infer a risk class from chart numbers."""
    risks=set();periods=set()
    for page in pages:
        text=' '.join(unicodedata.normalize('NFKC',page).split())
        risks.update(int(x) for x in SRI.findall(text))
        for value,unit in PERIOD.findall(text):
            value=float(value.replace(',','.'));unit=unit.lower()
            kind='years' if unit.startswith(('ann','year')) else 'months' if unit in ('mese','mesi','month','months') else 'days'
            if 0<value<=100*({'years':1,'months':12,'days':365}[kind]):periods.add((value,kind))
    period=None
    if len(periods)==1:
        value,unit=periods.pop();value=int(value) if value.is_integer() else value
        words={'years':('anno','anni'),'months':('mese','mesi'),'days':('giorno','giorni')}
        period={'value':value,'unit':unit,'label':str(value).replace('.',',')+' '+words[unit][value!=1]}
    return {'sri':next(iter(risks)) if len(risks)==1 else None,'recommended_holding_period':period,
        'sri_status':'verified_text' if len(risks)==1 else 'ambiguous' if risks else 'not_found',
        'holding_period_status':'verified_text' if period else 'not_found_or_ambiguous'}


@lru_cache(maxsize=128)
def _extract(pdf,isin):
    from pypdf import PdfReader
    costs=parse_kid_pdf(pdf,isin)
    pages=[page.extract_text(extraction_mode='layout') for page in PdfReader(BytesIO(pdf)).pages]
    return costs,parse_summary_text(pages)


def verified_summary(record,isin,root):
    """A dated snapshot suitable for freezing inside an individual proposal."""
    result={'status':'unavailable','sri':None,'recommended_holding_period':None,
        'source':record.get('source'),'document_date':record.get('document_date'),'pdf_sha256':record.get('pdf_sha256')}
    if not record.get('local_path') or not record.get('pdf_sha256'):return result
    try:
        from .catalog_sync import trusted
        root=Path(root).resolve();path=Path(record['local_path']);path=path if path.is_absolute() else root/path
        path=path.resolve()
        if not path.is_relative_to(root/'data/etf/kid/catalog') or not trusted(record['source']):raise ValueError('Unapproved KID evidence location')
        pdf=path.read_bytes()
        if hashlib.sha256(pdf).hexdigest()!=record['pdf_sha256']:raise ValueError('KID digest mismatch')
        costs,fields=_extract(pdf,isin)
        if costs.document_date!=record['document_date'] or costs.ongoing_percent!=Decimal(str(record['annual_percent'])):raise ValueError('KID evidence and recorded costs differ')
        result.update(copy.deepcopy(fields),status='verified' if fields['sri'] is not None and fields['recommended_holding_period'] else 'partial')
    except (OSError,ValueError,TypeError,KeyError):result['status']='requires_review'
    return result

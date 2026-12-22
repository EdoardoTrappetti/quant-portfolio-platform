"""Verify official PRIIPs PDFs by ISIN/date, archive evidence and ingest labelled costs.

A local upload alone is parsed for review, never treated as authenticated issuer evidence.
"""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3
from contextlib import closing
from urllib.parse import urljoin
import requests
from .catalog_sync import trusted
from .database import SCHEMA_PATH
from .etf_kid_parser import parse_kid_pdf
from .etf_cost_engine import ETFCostEngine
ROOT=Path(__file__).resolve().parents[2]
MAX_BYTES=10_000_000


def official_pdf(url,session=None):
    own=session is None;session=session or requests.Session()
    try:
        for _ in range(5):
            if not trusted(url):raise ValueError('Unapproved official issuer host')
            with session.get(url,timeout=(8,25),allow_redirects=False,stream=True) as response:
                if response.is_redirect:
                    url=urljoin(url,response.headers['Location']);continue
                response.raise_for_status();content=bytearray()
                for block in response.iter_content(65536):
                    content.extend(block)
                    if len(content)>MAX_BYTES:raise ValueError('PDF exceeds size limit')
                if not content.startswith(b'%PDF'):raise ValueError('Official URL did not return a PDF')
                return url,bytes(content)
        raise ValueError('Too many issuer redirects')
    finally:
        if own:session.close()


def ingest(*,isin,database,documents,as_of,official_url=None,pdf_path=None):
    if not official_url and not pdf_path:raise ValueError('Official URL or local PDF required')
    if pdf_path:
        p=Path(pdf_path)
        if p.stat().st_size>MAX_BYTES:raise ValueError('PDF exceeds size limit')
        pdf=p.read_bytes()
    source=None
    if official_url:
        source,remote=official_pdf(official_url)
        if pdf_path and hashlib.sha256(pdf).digest()!=hashlib.sha256(remote).digest():
            raise ValueError('Uploaded PDF does not match the official document')
        pdf=remote
    costs=parse_kid_pdf(pdf,isin)
    if date.fromisoformat(costs.document_date)>as_of:raise ValueError('Future document date')
    sha=hashlib.sha256(pdf).hexdigest();directory=Path(documents);directory.mkdir(parents=True,exist_ok=True)
    destination=directory/f'{isin}_{costs.document_date}_{sha}.pdf'
    if not destination.exists():destination.write_bytes(pdf)
    report={'isin':isin,'document_date':costs.document_date,'annual_management_administration_percent':str(costs.ongoing_percent),
        'annual_internal_transaction_percent':str(costs.transaction_percent) if costs.transaction_percent is not None else None,
        'source':source,'pdf_sha256':sha,'local_path':str(destination),'verified_on':str(as_of),
        'status':'verified_official_document' if source else 'parsed_upload_requires_official_source_verification',
        'cost_semantics':'Internal fund transaction estimate is distinct from broker commission; historical price returns already include product expenses'}
    if source:
        database=Path(database);database.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(database)) as conn,conn:
            conn.executescript(Path(SCHEMA_PATH).read_text())
            if not conn.execute('select 1 from etf_master where isin=?',(isin,)).fetchone():raise ValueError('Register this ISIN through catalog_sync before ingestion')
            ETFCostEngine(conn).record_kid_ongoing(isin,costs.ongoing_percent,valid_from=costs.document_date,source=source)
    destination.with_suffix('.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--isin',required=True)
    p.add_argument('--url');p.add_argument('--pdf',type=Path);p.add_argument('--as-of',type=date.fromisoformat,default=date.today())
    p.add_argument('--database',type=Path,default=ROOT/'data/etf/catalog_metadata.sqlite')
    p.add_argument('--documents',type=Path,default=ROOT/'data/etf/kid/catalog');a=p.parse_args()
    try:
        r=ingest(isin=a.isin,database=a.database,documents=a.documents,as_of=a.as_of,official_url=a.url,pdf_path=a.pdf)
        print(json.dumps(r,indent=2));return 0
    except (OSError,ValueError,requests.RequestException,sqlite3.Error) as exc:p.exit(2,str(exc)+'\n')
if __name__=='__main__':raise SystemExit(main())

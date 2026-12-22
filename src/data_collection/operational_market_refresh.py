"""Archive provider payloads and omit only an unfinished trailing close, never interior data."""
import argparse
from datetime import date
import hashlib
import json
import math
from pathlib import Path
from .etf_universe_pipeline import run
from .openbb_market_collector import fetch_bars


def clean_payload(value):
    if isinstance(value,float) and not math.isfinite(value):return None
    if isinstance(value,list):return [clean_payload(x) for x in value]
    if isinstance(value,dict):return {k:clean_payload(v) for k,v in value.items()}
    return value


def complete_tail(rows):
    rows=[dict(r) for r in rows];removed=[]
    dates=[date.fromisoformat(str(r['date'])[:10]) for r in rows]
    if dates!=sorted(set(dates)):raise ValueError('Provider dates must be unique and ordered')
    while rows:
        value=rows[-1].get('close')
        if value is not None and math.isfinite(float(value)):break
        removed.append(rows.pop())
    # Interior missing prices and invalid finite prices still fail the original pipeline.
    return rows,removed


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('catalog','cache','output-dir'):p.add_argument('--'+key,type=Path,required=True)
    for key in ('download-start','download-end','selection-cutoff','evaluation-end'):p.add_argument('--'+key,type=date.fromisoformat,required=True)
    a=p.parse_args();omissions=[];raw_dir=a.cache/'raw_provider';raw_dir.mkdir(parents=True,exist_ok=True)
    def fetch(symbol,start,end):
        original=clean_payload(fetch_bars(symbol,start,end));content=json.dumps(original,sort_keys=True,allow_nan=False).encode();sha=hashlib.sha256(content).hexdigest()
        dest=raw_dir/(symbol+'_'+sha+'.json')
        if not dest.exists():dest.write_bytes(content)
        rows,tail=complete_tail(original)
        omissions.append({'symbol':symbol,'raw_sha256':sha,'raw_path':str(dest),'trailing_sessions_without_close':[r['date'] for r in tail],
            'policy':'Unavailable trailing closes are not prices. No interpolation or interior deletion; original payload retained.'})
        return rows
    result=run(a.catalog,start=a.download_start,end=a.download_end,cutoff=a.selection_cutoff,evaluation_end=a.evaluation_end,cache=a.cache,output=a.output_dir,fetcher=fetch)
    (a.output_dir/'provider_payload_audit.json').write_text(json.dumps(omissions,indent=2)+'\n')
    print('Research-ready:',result['ready_for_research']);return 0 if result['ready_for_research'] else 2
if __name__=='__main__':raise SystemExit(main())

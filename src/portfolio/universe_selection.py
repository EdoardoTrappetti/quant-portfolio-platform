"""User-controlled exposure selection. Suggestions never replace explicit choices.

This produces an eligible-universe request, not weights, suitability advice or
an assurance of broker execution. A price audit is a separate, required step.
"""
import argparse
import json
from pathlib import Path
import unicodedata
from ..data_collection.etf_universe_pipeline import asset_id,digest,load_catalog

ROOT=Path(__file__).resolve().parents[2]


def normalize(text):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD',text.casefold())
                           if not unicodedata.combining(c)).replace('_',' ').split())


def taxonomy(catalog):
    groups=catalog.get('exposures',{})
    if not isinstance(groups,dict) or not groups:
        raise ValueError('Il catalogo deve dichiarare exposures come oggetto non vuoto.')
    aliases={}
    for key,value in groups.items():
        if (not isinstance(key,str) or not isinstance(value,dict) or not isinstance(value.get('label'),str)
            or not isinstance(value.get('aliases',[]),list) or any(not isinstance(a,str) for a in value.get('aliases',[]))):
            raise ValueError('Categoria o alias non validi nel catalogo.')
        for alias in [key,value['label'],*value.get('aliases',[])]:
            token=normalize(alias)
            if token in aliases and aliases[token]!=key:
                raise ValueError(f'Ambiguous exposure alias: {alias}')
            aliases[token]=key
    for a in catalog['assets']:
        if a['exposure'] not in groups:
            raise ValueError(f"Exposure has no definition: {a['exposure']}")
    return groups,aliases


def resolve(catalog,text):
    groups,aliases=taxonomy(catalog)
    key=aliases.get(normalize(text))
    if key is None:
        raise ValueError(f'Esposizione non riconosciuta o generica: {text}. Specifica una categoria con --list.')
    return key


def candidates(catalog,exposure):
    key=resolve(catalog,exposure)
    return [a for a in catalog['assets'] if a['exposure']==key and a.get('enabled',True)]


def exact_assets(catalog, values):
    """Resolve an exact, ordered universe; no category representative or replacement."""
    if not isinstance(values,list) or not 1<=len(values)<=50:
        raise ValueError('Scegli una lista non vuota di strumenti (massimo 50).')
    result=[]
    for value in values:
        found=[a for a in catalog['assets'] if value in (a['isin'],asset_id(a))] if isinstance(value,str) else []
        if len(found)!=1 or not found[0].get('enabled',True):
            raise ValueError('Strumento sconosciuto o escluso: '+str(value))
        if asset_id(found[0]) in {asset_id(a) for a in result}:
            raise ValueError('Strumento duplicato nella selezione.')
        result.append(found[0])
    return result


def build_selection(catalog_path,exposures,choices=None,recommendations=None,audit_path=None):
    catalog=load_catalog(catalog_path);groups,_=taxonomy(catalog)
    keys=[resolve(catalog,e) for e in exposures]
    if not keys or len(set(keys))!=len(keys):
        raise ValueError('Scegli categorie distinte e non vuote.')
    choices=choices or {}; recommendations=recommendations or {}
    def canonical(mapping):
        result={}
        for key,value in mapping.items():
            exposure=resolve(catalog,key)
            if exposure not in keys or exposure in result:
                raise ValueError('Scelta duplicata o riferita a una categoria non richiesta.')
            result[exposure]=value
        return result
    choices=canonical(choices);recommendations=canonical(recommendations)
    rows=[];selected=[];errors=[]
    audit=None; audit_ready=False; audit_cohort=[]
    if audit_path:
        audit=json.loads(Path(audit_path).read_text())
        if audit.get('catalog_sha256')!=digest(catalog_path):
            raise ValueError('Il report usa un catalogo diverso: aggiorna esplicitamente la verifica.')
        audit_ready=audit.get('ready_for_research',False)
        audit_cohort=audit.get('selected_assets',[])
        audit={r['asset_id']:r for r in audit['assets']}
    for key in keys:
        options=candidates(catalog,key)
        if not options: raise ValueError(f'Nessuno strumento attivo per {key}.')
        def pick(value):
            # ISIN or complete asset ID only: bare tickers can be ambiguous.
            found=[a for a in options if value in (a['isin'],asset_id(a))]
            if len(found)!=1: raise ValueError(f'Strumento non valido per la categoria {key}: {value}')
            return found[0]
        suggestion=pick(recommendations[key]) if key in recommendations else options[0]
        choice=pick(choices[key]) if key in choices else suggestion
        ident=asset_id(choice);selected.append(ident)
        record=audit.get(ident) if audit is not None else None
        state=('not_checked' if audit is None else 'not_in_audit' if record is None else
               'pass' if record['selection_status']=='eligible' and record['evaluation_status']=='pass' else 'blocked')
        if audit is not None and state!='pass': errors.append({'asset_id':ident,'code':'selected_instrument_not_data_ready'})
        if choice.get('historical_distributions') or choice['distribution_policy']=='Distributing':
            errors.append({'asset_id':ident,'code':'distribution_history_requires_ledger'})
        rows.append({'exposure':key,'label':groups[key]['label'],'requested_by_user':True,
            'suggested_asset':asset_id(suggestion),'selected_asset':ident,
            'selection_origin':'user_override' if key in choices else 'suggestion',
            'suggestion_origin':'external_model' if key in recommendations else 'catalogue_representative',
            'available_alternatives':[{'asset_id':asset_id(a),'name':a['name'],'product_type':a.get('product_type','ETF')} for a in options],
            'product_type':choice.get('product_type','ETF'),'replication':choice.get('replication'),
            'data_status':state,'notes':choice.get('notes',[])})
    # Product categories are mutually exclusive in the catalogue, never count a fund twice.
    if len(set(selected))!=len(selected): raise ValueError('Duplicazione dello stesso strumento.')
    return {'schema_version':1,'catalog_sha256':digest(catalog_path),
        'selection_status':'blocked' if errors else 'selection_valid','selected_assets':selected,
        'ready_for_estimation':bool(not errors and audit_ready and set(audit_cohort)==set(selected)),
        'preferences':rows,'errors':errors,'audit_sha256':digest(audit_path) if audit_path else None,
        'meaning':'User-constrained candidate universe only; selected assets may receive zero optimizer weight',
        'suggestion_policy':'Catalogue representatives are deterministic examples, not best-fund or profile suitability rankings',
        'next_step':'Audit the selected cohort jointly; individual passes do not certify common history or executable allocation'}


def pairs(values):
    output={}
    for value in values or []:
        if '=' not in value: raise ValueError('Usa categoria=ISIN per --choose e --suggest.')
        key,isin=value.split('=',1)
        if key in output: raise ValueError('Scelta duplicata.')
        output[key]=isin
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json')
    parser.add_argument('--list',action='store_true')
    parser.add_argument('--exposure',action='append',default=[])
    parser.add_argument('--choose',action='append',help='Exposure=ISIN; explicit user choice wins')
    parser.add_argument('--suggest',action='append',help='Exposure=ISIN; optional model recommendation')
    parser.add_argument('--audit',type=Path)
    parser.add_argument('--output',type=Path,default=ROOT/'data/processed/user_selection/universe.json')
    args=parser.parse_args()
    try:
        if args.list:
            catalog=load_catalog(args.catalog);groups,_=taxonomy(catalog)
            for key,group in groups.items():
                options=candidates(catalog,key)
                print(f"{key:40} {group['label']} ({len(options)})")
                for a in options: print(f"  {a['isin']} {a['ticker']:8} {a.get('product_type','ETF')} {a['name']}")
            return 0
        result=build_selection(args.catalog,args.exposure,pairs(args.choose),pairs(args.suggest),args.audit)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        temp=args.output.with_suffix('.tmp');temp.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n');temp.replace(args.output)
        for row in result['preferences']:
            print(f"{row['label']}: {row['selected_asset']} [{row['selection_origin']}; dati={row['data_status']}]")
        print(f"Stato: {result['selection_status']}. Salvato: {args.output}")
        return 2 if result['errors'] else 0
    except (OSError,ValueError,TypeError,KeyError) as exc:
        parser.exit(2,f'Cannot select investment universe: {exc}\n')


if __name__=='__main__': raise SystemExit(main())

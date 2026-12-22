"""Explain redundant ETF exposure without overriding the investor's choices."""
import argparse
from datetime import datetime,timezone
import json
from pathlib import Path
import math
from .lookthrough import analyze
from ..data_collection.etf_universe_pipeline import load_catalog,asset_id,digest
ROOT=Path(__file__).resolve().parents[2]

def advise(portfolio,catalog_path,directory,*,as_of,threshold=.60,min_coverage=.90,max_age_days=45):
    if not all(math.isfinite(x) and 0<x<=1 for x in (threshold,min_coverage)):raise ValueError('Invalid similarity thresholds')
    catalog=load_catalog(catalog_path);assets={asset_id(a):a for a in catalog['assets'] if a.get('enabled',True)}
    held={r['asset_id']:float(r['weight']) for r in portfolio if float(r['weight'])>1e-10}
    if not held or any(k not in assets for k in held):raise ValueError('Holdings absent from active catalogue')
    # Validate actual weights as well as running a catalogue-wide diagnostic.
    current=analyze(portfolio,directory,as_of=as_of,max_age_days=max_age_days)
    etfs=[a for a in assets if assets[a].get('product_type','ETF')=='ETF']
    full=analyze([{'asset_id':a,'weight':1/len(etfs)} for a in etfs],directory,as_of=as_of,max_age_days=max_age_days)
    states={r['asset_id']:r for r in full['funds']};coverage={}
    for key in etfs:
        state=states[key]
        if 'reported_holdings_weight' not in state:coverage[key]=0.;continue
        # Per-fund security coverage, independent of catalogue convention weights.
        one=analyze([{'asset_id':key,'weight':1.}],directory,as_of=as_of,max_age_days=max_age_days)
        coverage[key]=one['dimensions']['security']['known_portfolio_weight']
    pairs={frozenset((r['left'],r['right'])):r for r in full['pair_overlaps']};alerts=[];checks=[]
    for i,left in enumerate(sorted(held)):
        for right in sorted(held)[i+1:]:
            if assets[left].get('product_type')!='ETF' or assets[right].get('product_type')!='ETF':continue
            pair=pairs.get(frozenset((left,right)))
            known=pair['known_security_overlap_lower_bound'] if pair else None
            enough=pair is not None and min(coverage.get(left,0),coverage.get(right,0))>=min_coverage and pair['reference_date_gap_days']<=max_age_days
            status='high_overlap' if known is not None and known>=threshold else 'below_threshold_on_covered_data' if enough else 'insufficient_evidence'
            checks.append({'left':left,'right':right,'status':status,'overlap_lower_bound':known,'coverage_sufficient':enough})
            if status!='high_overlap':continue
            alternatives=[]
            for candidate in sorted(etfs):
                if candidate in held or coverage.get(candidate,0)<min_coverage:continue
                q=pairs.get(frozenset((candidate,right)))
                if not q or coverage.get(right,0)<min_coverage or q['reference_date_gap_days']>max_age_days:continue
                if q['known_security_overlap_lower_bound']>=threshold:continue
                alternatives.append({'asset_id':candidate,'name':assets[candidate]['name'],'exposure':assets[candidate]['exposure'],
                    'overlap_with_counterpart':q['known_security_overlap_lower_bound'],
                    'same_exposure_as_replaced_fund':assets[candidate]['exposure']==assets[left]['exposure'],
                    'status':'candidate_requires_profile_market_data_cost_and_broker_checks'})
            alternatives.sort(key=lambda r:(not r['same_exposure_as_replaced_fund'],r['overlap_with_counterpart'],r['asset_id']))
            alerts.append({'left':left,'right':right,'overlap_lower_bound':known,'coverage_sufficient':enough,
                'reference_date_gap_days':pair['reference_date_gap_days'],
                'message':'Questi ETF condividono una parte elevata dei titoli: aggiungerli entrambi può aumentare poco la diversificazione.',
                'action':'review_pair_keep_user_choice','replacement_side':left,'alternative_counterpart':right,
                'alternatives':alternatives[:5],'top_shared_securities':pair.get('top_shared_securities',[])})
    return {'schema_version':1,'as_of':as_of,'policy':{'overlap_warning_threshold':threshold,'min_security_coverage':min_coverage,'max_age_days':max_age_days,
        'threshold_origin':'configurable research heuristic, not a universal suitability rule'},
        'catalog_sha256':digest(catalog_path),'alerts':alerts,'pair_checks':checks,
        'unassessed_assets':[a for a in held if assets[a].get('product_type')!='ETF' or coverage.get(a,0)<min_coverage],
        'evidence':full['evidence'],'portfolio_coverage':current['dimensions']['security'],
        'allocation_changed':False,'user_override_allowed':True,
        'limitations':['Security overlap is not correlation or a forecast','Low measured overlap does not guarantee diversification',
          'Different share classes and issuer identities are not aggregated without evidence','Alternative exposures may differ and require a new allocation/profile check',
          'Current compositions cannot be injected into historical decisions']}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--allocation',type=Path);p.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json')
    p.add_argument('--directory',type=Path,default=ROOT/'data/holdings');p.add_argument('--threshold',type=float,default=.6)
    p.add_argument('--as-of',default=None);p.add_argument('--output',type=Path,default=ROOT/'data/processed/similarity_tr/similarity.json')
    a=p.parse_args()
    if a.allocation:portfolio=json.loads(a.allocation.read_text())['portfolio']
    else:
        # Illustrative review basket only; not a new portfolio recommendation.
        assets=[x for x in load_catalog(a.catalog)['assets'] if x.get('enabled',True) and x['ticker'] in ('EUNL','SXR8','VWCE')]
        portfolio=[{'asset_id':asset_id(x),'weight':1/len(assets)} for x in assets]
    result=advise(portfolio,a.catalog,a.directory,as_of=a.as_of or datetime.now(timezone.utc).isoformat(),threshold=a.threshold)
    result['input_mode']='supplied_allocation' if a.allocation else 'illustrative_overlap_review_basket_not_recommended_allocation'
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    for r in result['alerts']:print(r['left'].split('|')[2],r['right'].split('|')[2],f"{r['overlap_lower_bound']:.2%}",r['message'])
    print('Non valutabili:',len(result['unassessed_assets']),'Pesi modificati:',False);print(a.output)
if __name__=='__main__':main()

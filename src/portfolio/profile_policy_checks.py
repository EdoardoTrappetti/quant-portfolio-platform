"""Deterministic mathematical checks of risk budgets, not independent suitability certification."""
import argparse
import json
from pathlib import Path
import numpy as np
from .personalized_allocation import load_profile,risk_constraints
from .scalable_cost_allocation import allocate
ROOT=Path(__file__).resolve().parents[2]


def check(profiles_path,seed=20261209):
    rng=np.random.default_rng(seed);assets=[{'exposure':e,'product_type':t} for e,t in [('developed_equity','ETF'),('developed_small_cap_equity','ETF'),('eurozone_government_bonds','ETF'),('eurozone_inflation_linked_bonds','ETF'),('gold','ETC')]]
    rows=[]
    for scenario in range(8):
        x=rng.normal(size=(5,5));cov=x@x.T*.002+np.eye(5)*.005;mu=rng.uniform(-.03,.12,size=5)
        for name in ('prudente','bilanciato','dinamico'):
            p=load_profile(profiles_path,name);upper,A,b=risk_constraints(assets,p,.65)
            result=allocate(10000,np.zeros(5),mu,cov,gamma=p['gamma'],upper=upper,group_matrix=A,group_caps=b,fee=1,spread_bps=10,horizon=1)
            w=result['weights'];valid=bool(np.all(w>=-1e-8) and abs(w.sum()-1)<1e-8 and np.all(w<=upper+1e-8) and np.all(A@w<=b+1e-8) and abs(result['post_equity']+result['cost']-10000)<1e-7)
            if not valid:raise RuntimeError('Risk policy/accounting check failed')
            rows.append({'scenario':scenario,'profile':name,'status':'pass','estimated_volatility':float(np.sqrt(w@cov@w))})
    # Same universe, covariance and constraints: gamma effect checked separately from profile caps.
    low=allocate(10000,[0,0],[.12,.03],np.diag([.09,.01]),gamma=3,upper=[1,1],fee=0,spread_bps=0,horizon=1)
    high=allocate(10000,[0,0],[.12,.03],np.diag([.09,.01]),gamma=30,upper=[1,1],fee=0,spread_bps=0,horizon=1)
    cov=np.diag([.09,.01]);monotonic=bool(high['weights']@cov@high['weights']<=low['weights']@cov@low['weights']+1e-9)
    if not monotonic:raise RuntimeError('Risk aversion check failed')
    return {'status':'mathematical_policy_checks_passed','seed':seed,'cases':rows,'higher_gamma_reduces_estimated_risk':monotonic,
        'independent_suitability_review':'not_performed','future_performance_validation':'awaiting_observations',
        'interpretation':'Synthetic stress inputs validate software constraints only. They are not investment performance evidence and do not establish that a profile suits a person.'}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--profiles',type=Path,default=ROOT/'config/risk_profiles.json');p.add_argument('--output',type=Path,default=ROOT/'data/processed/catalog_extension/profile_policy_checks.json');a=p.parse_args()
    r=check(a.profiles);a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(r,indent=2)+'\n');print(r['status']);print(a.output)
if __name__=='__main__':main()

"""Explicit research execution model: continuous positions, fixed simulated fees, zero cash.

The deterministic weight grid approximates the continuous optimum. It does not
claim that fractional orders are supported by a broker. Every candidate is
self-financing, selling before buying, with actual BUY/SELL scenario costs.
"""

from itertools import product
import math

import numpy as np

from .portfolio_optimizer import negative_mean_variance


def weight_grid(size, cap, step=.01, limit=10000):
    if size<1 or not 0<cap<=1 or size*cap<1-1e-12 or not 0<step<=1:
        raise ValueError('Infeasible fully invested weight limits or grid step')
    divisions=round(1/step)
    if not math.isclose(divisions*step,1,abs_tol=1e-10):
        raise ValueError('Weight step must divide one exactly, e.g. 0.01')
    maximum=int(math.floor(cap*divisions+1e-10))
    result=[]
    def visit(prefix,remaining):
        places=size-len(prefix)
        if places==1:
            if 0<=remaining<=maximum:
                result.append(np.array([*prefix,remaining],dtype=float)/divisions)
                if len(result)>limit:
                    raise ValueError('Weight grid exceeds limit; select a coarser step or a smaller fixed universe')
            return
        for value in range(max(0,remaining-maximum*(places-1)),min(maximum,remaining)+1):
            visit([*prefix,value],remaining-value)
    visit([],divisions)
    # Equal weights remain admissible when 1/n is not an integer grid point.
    result.append(np.repeat(1/size,size))
    return result


def capped_projection(weights,cap):
    lo,hi=float(min(weights)-cap),float(max(weights))
    for _ in range(80):
        middle=(lo+hi)/2
        if np.clip(weights-middle,0,cap).sum()>1:
            lo=middle
        else:
            hi=middle
    result=np.clip(weights-(lo+hi)/2,0,cap)
    result[np.argmax(result)]+=1-result.sum()
    return result


def execute_target(equity,held,target,fee,half_spread,patterns):
    """Solve the post-cost equity equation for each BUY/HOLD/SELL sign pattern."""
    epsilon=max(1e-8,equity*1e-12)
    if (np.min(target)<-1e-12 or abs(target.sum()-1)>1e-10
            or not np.isfinite(target).all()):
        raise ValueError('Target must be nonnegative and sum to one')
    fixed=(patterns!=0).sum(axis=1)*fee
    after=(equity-fixed+half_spread*(patterns@held))/(1+half_spread*(patterns@target))
    differences=after[:,None]*target[None,:]-held[None,:]
    actual=np.where(differences>epsilon,1,np.where(differences < -epsilon,-1,0))
    valid=np.flatnonzero((after>0)&np.all(actual==patterns,axis=1))
    for index in valid:
        values=after[index]*target
        delta=differences[index]
        orders=[]
        for asset,change in enumerate(delta):
            if abs(change)<=epsilon:
                continue
            side='BUY' if change>0 else 'SELL'
            notional=abs(float(change))
            spread_cost=notional*half_spread
            execution=notional+spread_cost if side=='BUY' else notional-spread_cost
            flow=-execution-fee if side=='BUY' else execution-fee
            orders.append({'asset_index':asset,'side':side,'midpoint_value':notional,
                           'execution_value':execution,'commission':fee,'spread_cost':spread_cost,
                           'fx_cost':0.0,'cash_flow':flow})
        orders.sort(key=lambda order:(order['side']!='SELL',-order['cash_flow'] if order['side']=='SELL' else order['asset_index']))
        cash=float(equity-held.sum())
        financed=True
        for order in orders:
            cash+=order['cash_flow']
            if cash < -epsilon:
                financed=False; break
        commission=fee*len(orders)
        spread=sum(order['spread_cost'] for order in orders)
        residual=equity-float(values.sum())-commission-spread
        if not financed or abs(cash)>epsilon or abs(residual)>epsilon:
            continue
        yield {'values':values,'weights':values/values.sum(),'orders':orders,
               'post_equity':float(values.sum()),'commission':commission,'spread_cost':spread,
               'cost':commission+spread,'cash':0.0,'accounting_residual':float(residual),
               'traded_value':sum(order['midpoint_value'] for order in orders)}


def allocate(equity,held,mu,covariance,*,gamma,cap,fee,spread_bps,targets,stale=False,horizon=1/12):
    held=np.asarray(held,dtype=float)
    size=len(held)
    if (not size or any(not math.isfinite(float(x)) for x in (equity,gamma,cap,fee,spread_bps,horizon))
            or equity<=0 or gamma<=0 or fee<0 or not 0<=spread_bps<20000 or horizon<=0
            or not 0<cap<=1 or size*cap<1-1e-12 or not np.isfinite(held).all()
            or np.any(held<0) or held.sum()>equity+max(1e-8,equity*1e-12)):
        raise ValueError('Invalid capital, holdings, costs, risk aversion or weight constraints')
    if 3**size>20000:
        raise ValueError('Too many sign patterns for this explicit research search')
    patterns=np.asarray(list(product((-1,0,1),repeat=size)),dtype=float)
    half_spread=spread_bps/20000
    initial=held.sum()<equity*.999999999
    current=held/equity
    hold_admissible=not initial and max(current)<=cap+1e-10
    if not stale:
        mu,covariance=np.asarray(mu,dtype=float),np.asarray(covariance,dtype=float)
        if (mu.shape!=(size,) or covariance.shape!=(size,size) or not np.isfinite(mu).all()
                or not np.isfinite(covariance).all() or not np.allclose(covariance,covariance.T)
                or np.linalg.eigvalsh(covariance).min() < -1e-9):
            raise ValueError('Invalid conditional means or covariance')
    elif initial:
        raise ValueError('Cannot make an initial full investment without an available model')
    candidates=list(targets)
    if hold_admissible:
        candidates.append(current)
    if held.sum()>0:
        candidates.append(capped_projection(held/held.sum(),cap))
    best=None; examined=0
    for target in candidates:
        target=np.asarray(target,dtype=float)
        if max(target)>cap+1e-10:
            continue
        executions=list(execute_target(equity,held,target,fee,half_spread,patterns))
        # For identical final weights, do not consider redundant fee-burning financing paths.
        for candidate in ([max(executions,key=lambda item:item["post_equity"])] if executions else []):
            examined+=1
            if stale:
                # No fresh forecast is substituted: preserve holdings, or repair only a weight limit.
                score=(-candidate['traded_value']/equity,-candidate['cost']/equity)
            else:
                normalized=candidate['values']/equity
                utility=float(normalized.sum()-1-horizon*negative_mean_variance(normalized,mu,covariance,gamma))
                candidate['utility']=utility
                score=(round(utility,13),-len(candidate['orders']),-candidate['cost']/equity)
            if best is None or score>best[0]:
                best=score,candidate
    if best is None:
        raise ValueError('Capital or constraints cannot finance a fully invested allocation under this scenario')
    result=best[1]
    result['decision']='REBALANCE' if result['orders'] else 'HOLD'
    result['reason']=('macro_unavailable_constraint_repair' if result['orders'] else 'macro_unavailable_hold') if stale else (
        'initial_allocation' if initial else 'max_weight_constraint' if not hold_admissible
        else 'utility_gain' if result['orders'] else 'cost_aware_no_trade')
    result['search']={'method':'deterministic_weight_grid_and_hold_projection',
                      'feasible_candidates':examined,'continuous_optimality_guaranteed':False}
    if not stale:
        hold_utility=float(-horizon*negative_mean_variance(held/equity,mu,covariance,gamma))
        result['hold_utility']=hold_utility
        result['utility_gain']=result['utility']-hold_utility
    return result

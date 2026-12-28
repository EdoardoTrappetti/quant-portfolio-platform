"""Deterministic bounded support search with exact target execution, not a global MIQP.

QP proposals/pruning/blends replace the exponential grid. For each proposed
weight vector, a linear number of sign intervals replaces 3**N executions.
Existing self-financing order accounting is reused without modification.
"""
import math
import numpy as np
from scipy.optimize import linprog,minimize
from .continuous_cost_allocation import execute_target
from .portfolio_optimizer import negative_mean_variance


def patterns_for_target(equity,held,target):
    epsilon=max(1e-8,equity*1e-12)
    cuts={0.,float(equity)}
    for value,weight in zip(held,target):
        if weight>0:
            for change in (-epsilon,0.,epsilon):
                point=(value+change)/weight
                if 0<point<equity: cuts.add(float(point))
    cuts=sorted(cuts)
    probes=[*cuts,*((a+b)/2 for a,b in zip(cuts,cuts[1:]))]
    patterns=[];seen=set()
    for value in probes:
        delta=value*target-held
        sign=tuple(np.where(delta>epsilon,1,np.where(delta < -epsilon,-1,0)))
        if sign not in seen: patterns.append(sign);seen.add(sign)
    return np.asarray(patterns,dtype=float)


def execute(equity,held,target,fee,spread_bps,fee_model=None):
    held=np.asarray(held,dtype=float);target=np.asarray(target,dtype=float)
    if fee_model is not None:
        from .priced_execution import compile_costs,execute_priced
        costs=compile_costs(fee_model)
        if costs.constant is None:return execute_priced(equity,held,target,spread_bps,costs)
        fee=costs.constant
    possibilities=list(execute_target(equity,np.asarray(held),np.asarray(target),fee,
                                      spread_bps/20000,patterns_for_target(equity,held,target)))
    return max(possibilities,key=lambda item:item['post_equity']) if possibilities else None


def allocate(equity,held,mu,covariance,*,gamma,upper,group_matrix=None,group_caps=None,
             fee,spread_bps,horizon=1/12,inflation=None,fee_model=None):
    held=np.asarray(held,dtype=float);mu=np.asarray(mu,dtype=float)
    cov=np.asarray(covariance,dtype=float);upper=np.asarray(upper,dtype=float)
    n=len(held)
    if (n<1 or mu.shape!=(n,) or cov.shape!=(n,n) or upper.shape!=(n,)
        or any(not math.isfinite(float(x)) for x in (equity,gamma,fee,spread_bps,horizon))
        or equity<=0 or gamma<=0 or fee<0 or not 0<=spread_bps<20000 or horizon<=0
        or any(not np.isfinite(x).all() for x in (held,mu,cov,upper))
        or (held<0).any() or held.sum()>equity+max(1e-8,equity*1e-12)
        or (upper<0).any() or (upper>1).any() or not np.allclose(cov,cov.T,atol=1e-10,rtol=0)
        or np.linalg.eigvalsh(cov).min() < -1e-10):
        raise ValueError('Invalid capital, risk, moments, holdings or execution parameters')
    if inflation is not None and (not math.isfinite(inflation) or inflation<=-1):
        raise ValueError('Annual inflation must be finite and greater than -100%')
    factor=(1+inflation)**horizon if inflation is not None else 1.
    if not math.isfinite(factor) or factor<=0: raise ValueError('Invalid inflation horizon factor')
    A=np.empty((0,n)) if group_matrix is None else np.asarray(group_matrix,dtype=float)
    b=np.empty(0) if group_caps is None else np.asarray(group_caps,dtype=float)
    if b.ndim!=1: raise ValueError('Group caps must be a vector')
    if A.ndim!=2 or A.shape!=(len(b),n) or not np.isfinite(A).all() or not np.isfinite(b).all():
        raise ValueError('Invalid group constraints')
    if (A<0).any() or (b<0).any() or (b>1).any(): raise ValueError('Invalid group exposure caps')
    def admissible(w):
        return (np.isfinite(w).all() and abs(w.sum()-1)<1e-8 and min(w)>=-1e-10
                and np.all(w<=upper+1e-8) and np.all(A@w<=b+1e-8))
    if fee_model is not None:
        from .priced_execution import compile_costs
        fee_model=compile_costs(fee_model)
        if len(fee_model.ids)!=n:raise ValueError('Missing instrument tariff')
    failures=[];targets=[];seen=set()
    def offer(w):
        w=np.asarray(w,dtype=float).copy();w[np.abs(w)<1e-12]=0
        if not admissible(w): return
        w[np.argmax(w)]+=1-w.sum()
        key=tuple(np.round(w,11))
        if key not in seen: targets.append(w);seen.add(key)
    def qp(active,returns):
        bounds=[(0,float(limit) if keep else 0) for limit,keep in zip(upper,active)]
        feasible=linprog(np.zeros(n),A_ub=A if len(b) else None,b_ub=b if len(b) else None,
                        A_eq=np.ones((1,n)),b_eq=[1.],bounds=bounds,method='highs')
        if not feasible.success: return None
        cons=[{'type':'eq','fun':lambda w:w.sum()-1,'jac':lambda w:np.ones(n)}]
        if len(b): cons.append({'type':'ineq','fun':lambda w:b-A@w,'jac':lambda w:-A})
        result=minimize(lambda w:negative_mean_variance(w,returns,cov,gamma),feasible.x,
            jac=lambda w:gamma*cov@w-returns,method='SLSQP',bounds=bounds,constraints=cons,
            options={'ftol':1e-12,'maxiter':600})
        if result.success and admissible(result.x): return result.x
        failures.append(str(result.message));return feasible.x
    dense=qp(np.ones(n,dtype=bool),mu)
    if dense is None: raise ValueError('Profile and user exposures cannot satisfy full investment and weight limits')
    offer(dense)
    offer(qp(np.ones(n,dtype=bool),np.zeros(n)))
    # Sparse proposals internalize fixed-order costs when scored using exact execution.
    active=dense>1e-8
    while active.sum()>1:
        solution=qp(active,mu)
        if solution is None: break
        offer(solution)
        candidates=sorted(np.flatnonzero(active),key=lambda i:(solution[i],i))
        next_solution=None
        for remove in candidates:
            reduced=active.copy();reduced[remove]=False
            proposed=qp(reduced,mu)
            if proposed is not None:
                active=reduced;next_solution=proposed;break
        if next_solution is None: break
        offer(next_solution)
    current=held/equity
    hold_ok=admissible(current)
    if hold_ok:
        offer(current)
        for target in list(targets):
            for fraction in (.25,.5,.75): offer((1-fraction)*current+fraction*target)
    def utility(values):
        y=values/equity
        expected=float((y.sum()+horizon*(mu@y))/factor-1)
        variance=float(horizon*(y@cov@y)/factor**2)
        return expected-gamma/2*variance,expected,max(0.,variance)
    best=None;examined=0
    for w in targets:
        result=execute(equity,held,w,fee,spread_bps,fee_model)
        if result is None: continue
        score,expected,variance=utility(result['values'])
        examined+=1
        rank=(round(score,13),-len(result['orders']),-result['cost'])
        if best is None or rank>best[0]: best=rank,result,score,expected,variance
    if best is None: raise ValueError('Insufficient capital to finance a fully invested portfolio under stated costs')
    _,result,score,expected,variance=best
    before=float((1+horizon*(mu@current))/factor-1-gamma/2*horizon*(current@cov@current)/factor**2)
    result.update(utility=score,utility_before=before,utility_gain=score-before,
        horizon_expected_return_after_costs=expected,horizon_variance=variance,
        decision='REBALANCE' if result['orders'] else 'HOLD',
        reason=('cost_aware_no_trade' if not result['orders'] else 'utility_gain' if hold_ok
                else 'initial_allocation' if held.sum()<equity-1e-7 else 'constraint_repair'),
        hold_admissible=bool(hold_ok),search={'method':'deterministic_QP_support_pruning_and_blends',
            'feasible_candidates':examined,'proposal_count':len(targets),'continuous_optimality_guaranteed':False,
            'target_execution':'exact_tariff_and_sign_intervals' if fee_model is not None else 'exact_piecewise_sign_intervals_reusing_step_4_13_accounting',
            'qp_failures':failures},inflation=inflation)
    if not admissible(result['weights']): raise RuntimeError('Final weights violate user/profile constraints')
    return result

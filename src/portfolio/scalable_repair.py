"""No-forecast holding/constraint repair, reusing exact research accounting."""
import numpy as np
from scipy.optimize import linprog,minimize
from .scalable_cost_allocation import execute


def equal_target(upper,A,b):
    n=len(upper);w=np.repeat(1/n,n)
    constraints=[{'type':'eq','fun':lambda x:x.sum()-1,'jac':lambda x:np.ones(n)},
                 {'type':'ineq','fun':lambda x:b-A@x,'jac':lambda x:-A}]
    feasible=linprog(np.zeros(n),A_ub=A,b_ub=b,A_eq=np.ones((1,n)),b_eq=[1],bounds=list(zip(np.zeros(n),upper)),method='highs')
    if not feasible.success: raise ValueError('Infeasible profile/universe')
    result=minimize(lambda x:float(np.sum((x-w)**2)),feasible.x,jac=lambda x:2*(x-w),
                    method='SLSQP',constraints=constraints,bounds=list(zip(np.zeros(n),upper)),options={'ftol':1e-12,'maxiter':600})
    if not result.success: raise ValueError('Constrained equal-weight projection failed')
    return result.x


def repair(equity,held,*,upper,A,b,fee,spread_bps,fee_model=None):
    held=np.asarray(held,dtype=float);n=len(held)
    if equity<=0 or held.sum()<=0 or abs(held.sum()-equity)>max(1e-7,equity*1e-10):
        raise ValueError('No fresh model for initial full investment')
    current=held/equity
    if np.all(current<=upper+1e-9) and np.all(A@current<=b+1e-9):
        target=current
    else:
        # Minimize L1 distance with auxiliary turnover variables; no return forecast invented.
        I=np.eye(n);zero=np.zeros((len(b),n))
        matrix=np.vstack([np.column_stack([A,zero]),np.column_stack([I,-I]),np.column_stack([-I,-I])])
        rhs=np.r_[b,current,-current]
        solution=linprog(np.r_[np.zeros(n),np.ones(n)],A_ub=matrix,b_ub=rhs,
            A_eq=np.array([np.r_[np.ones(n),np.zeros(n)]]),b_eq=[1],
            bounds=[*(zip(np.zeros(n),upper)),*((0,None) for _ in range(n))],method='highs')
        if not solution.success: raise ValueError('Cannot repair profile limits')
        target=solution.x[:n]
    result=execute(equity,held,target,fee,spread_bps,fee_model)
    if result is None: raise ValueError('Insufficient funds for mandatory constraint repair')
    result.update(decision='REBALANCE' if result['orders'] else 'HOLD',
        reason='macro_unavailable_constraint_repair' if result['orders'] else 'macro_unavailable_hold',
        utility=None,utility_gain=None,search={'method':'L1_linear_constraint_repair_no_forecast','continuous_optimality_guaranteed':False})
    return result

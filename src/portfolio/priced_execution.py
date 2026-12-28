"""Self-financing execution with per-instrument BUY/SELL min/max percentage fees.

For a fixed target, split post-cost wealth at trade-sign and tariff kinks.
Within each open interval the budget equation is affine; test its root and
the breakpoints explicitly. No fee averaging or post-hoc portfolio deduction.
"""
import math
import numpy as np
from ..brokers.broker_database import OrderCostRule,AppliedTariff
from ..brokers.transaction_cost_engine import Order,price_order
from decimal import Decimal


class Costs:
    def __init__(self,model,ids=None):
        if model.get('schema_version')!=1:raise ValueError('Unknown order cost model')
        rows=model['assets'];mapping={r['asset_id']:r for r in rows}
        if not rows or len(mapping)!=len(rows):raise ValueError('Distinct tariff asset IDs required')
        ids=list(mapping) if ids is None else list(ids)
        if len(set(ids))!=len(ids) or set(ids)-set(mapping):raise ValueError('Missing per-asset order tariff')
        self.ids=ids;self.rows=[mapping[i] for i in ids];self.rules=[]
        for row in self.rows:
            sides={}
            for side in ('BUY','SELL'):
                components=row[side]['components']
                if not components:raise ValueError('Explicit fee components required, including zero')
                sides[side]=[OrderCostRule(side,'EUR',**c) for c in components]
            self.rules.append(sides)
        fees=[]
        for side in self.rules:
            for rules in side.values():
                if any(r.percentage_rate or r.minimum_fee is not None or r.maximum_fee is not None for r in rules):
                    self.constant=None;return
                fees.append(float(sum((r.fixed_fee for r in rules),Decimal(0))))
        self.constant=fees[0] if all(f==fees[0] for f in fees) else None

    def charge(self,index,side,notional):
        amount=Decimal(str(notional))
        return float(sum((price_order(Order(side,amount),AppliedTariff(0,'Model','Saved','scenario','2000-01-01',None,
            'saved scoped tariff','2000-01-01',rule)).fee for rule in self.rules[index][side]),Decimal(0)))

    def fast(self,index,side,notional):
        fee=slope=0.
        for rule in self.rules[index][side]:
            rate=float(rule.percentage_rate)/100;part=float(rule.fixed_fee)+notional*rate
            derivative=rate
            if rule.minimum_fee is not None and part<float(rule.minimum_fee):part=float(rule.minimum_fee);derivative=0.
            if rule.maximum_fee is not None and part>float(rule.maximum_fee):part=float(rule.maximum_fee);derivative=0.
            fee+=part;slope+=derivative
        return fee,slope

    def kinks(self,index,side):
        for rule in self.rules[index][side]:
            rate=float(rule.percentage_rate)/100
            if rate:
                for bound in (rule.minimum_fee,rule.maximum_fee):
                    if bound is not None:
                        cut=(float(bound)-float(rule.fixed_fee))/rate
                        if cut>0:yield cut


def compile_costs(model,ids=None):
    if isinstance(model,Costs):
        if ids is not None and list(ids)!=model.ids:raise ValueError('Compiled tariff asset ordering mismatch')
        return model
    return Costs(model,ids)


def execute_priced(equity,held,target,spread_bps,model):
    costs=compile_costs(model);held=np.asarray(held,dtype=float);target=np.asarray(target,dtype=float)
    if len(costs.ids)!=len(held) or len(target)!=len(held):raise ValueError('Tariff/target ordering mismatch')
    if not np.isfinite(target).all() or np.min(target)<0 or abs(target.sum()-1)>1e-10:raise ValueError('Invalid target weights')
    if equity<=0 or not math.isfinite(equity) or not np.isfinite(held).all() or min(held)<0 or held.sum()>equity+max(1e-8,equity*1e-12) or not 0<=spread_bps<20000:raise ValueError('Invalid execution budget or spread')
    h=spread_bps/20000;epsilon=max(1e-8,equity*1e-12);cuts={0.,float(equity)}
    for i,(value,weight) in enumerate(zip(held,target)):
        if weight<=0:continue
        for delta in (-epsilon,0.,epsilon):
            point=(value+delta)/weight
            if 0<point<equity:cuts.add(float(point))
        for side,sign in (('BUY',1),('SELL',-1)):
            for notional in costs.kinks(i,side):
                point=(value+sign*notional/(1+sign*h))/weight
                if 0<point<equity:cuts.add(float(point))
    cuts=sorted(cuts)
    def budget(wealth):
        residual=wealth-equity;slope=1.
        for i,delta in enumerate(wealth*target-held):
            if abs(delta)<=epsilon:continue
            sign=1 if delta>0 else -1;side='BUY' if sign==1 else 'SELL'
            notional=abs(float(delta))*(1+sign*h)
            fee,derivative=costs.fast(i,side,notional)
            residual+=abs(delta)*h+fee
            slope+=sign*target[i]*(h+derivative*(1+sign*h))
        return residual,slope
    probes=list(cuts)
    for lo,hi in zip(cuts,cuts[1:]):
        midpoint=(lo+hi)/2;residual,slope=budget(midpoint)
        if abs(slope)>1e-14:
            root=midpoint-residual/slope
            if lo<=root<=hi:probes.append(root)
    best=None
    for wealth in probes:
        if wealth<=0 or wealth>equity:continue
        values=wealth*target;orders=[];delta=values-held
        for i,change in enumerate(delta):
            if abs(change)<=epsilon:continue
            side='BUY' if change>0 else 'SELL';mid=abs(float(change));spread=mid*h
            execution=mid+spread if side=='BUY' else mid-spread
            fee=costs.charge(i,side,execution)
            orders.append({'asset_index':i,'side':side,'midpoint_value':mid,'execution_value':execution,
                'commission':fee,'spread_cost':spread,'fx_cost':0.,'cash_flow':(-execution if side=='BUY' else execution)-fee})
        orders.sort(key=lambda o:(o['side']!='SELL',-o['cash_flow'] if o['side']=='SELL' else o['asset_index']))
        cash=float(equity-held.sum());financed=True
        for order in orders:
            cash+=order['cash_flow']
            if cash < -epsilon:financed=False;break
        fee=sum(o['commission'] for o in orders);spread=sum(o['spread_cost'] for o in orders)
        residual=equity-float(values.sum())-fee-spread
        if not financed or abs(cash)>epsilon or abs(residual)>epsilon:continue
        result={'values':values,'weights':values/values.sum(),'orders':orders,'post_equity':float(values.sum()),
            'commission':fee,'spread_cost':spread,'cost':fee+spread,'cash':0.,'accounting_residual':residual,
            'traded_value':sum(o['midpoint_value'] for o in orders)}
        if best is None or result['post_equity']>best['post_equity']:best=result
    return best

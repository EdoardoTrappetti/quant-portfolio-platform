"""Show the frontend backend readiness and historical summary without starting a server."""
from .service import InvestmentService,ServiceError

def main():
    service=InvestmentService()
    try:r=service.readiness()
    except ServiceError as exc:print(exc.code,str(exc));return 2
    assets=r['assets'];print('Backend:',r['status']);print('Strumenti:',len(assets));print('KID verificati:',sum(bool(a['kid'].get('pdf_sha256')) for a in assets));print('ETF con composizione completa:',sum(a['composition'] is not None for a in assets))
    print('Presenti nell’elenco pubblico Trade Republic:',sum(a['broker_public_listed'] for a in assets))
    print('Ordini:', 'richiedono conferma nel conto; nessun ordine automatico')
    for a in assets:
        if a['replacement_for']:print('Sostituzione:',a['replacement_for'],'→',a['ticker'],a['exposure_change_note'])
    performance=service.performance();print('Backtest:',performance['start'],'→',performance['end'],len(performance['assets']),'strumenti',len(performance['cases']),'confronti')
    for name,c in performance['cases'].items():
        if name.startswith('bilanciato__') and name.split('__')[1] in ('rolling_markov','rolling_independent','expanding_markov','expanding_independent'):
            print(name,f"rendimento {c['total_net_return']:+.2%}; volatilità {c['annualized_volatility_daily']:.2%}")
    return 0
if __name__=='__main__':raise SystemExit(main())

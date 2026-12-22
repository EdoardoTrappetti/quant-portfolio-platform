# Presentazione XPROJECT

Dalla radice del repository:

```bash
source .venv/bin/activate
python -m streamlit run app.py --server.address 127.0.0.1 --theme.base light
```

Aprire http://localhost:8501. Il frontend legge un report reale già calcolato: cambiare metodo o finestra seleziona il relativo risultato, non modifica i dati né invia ordini.

## Rigenerare il confronto

```bash
python -m src.portfolio.real_data_walk_forward \
  --market-provenance data/processed/presentation_inputs/market_provenance.json \
  --end 2026-10 --months 36 --capital 10000 --gamma 10 \
  --max-weight 0.65 --scenario-fee 1 --scenario-spread-bps 10 \
  --weight-step 0.05 \
  --output data/processed/presentation/walk_forward_3y.json
```

Griglia al 5% per l'universo a quattro ETF: ricerca approssimata. Non certifica l'ottimo continuo. Costi ipotetici concordati, nessuna tariffa ufficiale aggiunta. Quote continue nel modello, non conferma del supporto frazionario di un broker. TER già incorporati nei prezzi. Tre mesi con segnale macro vecchio restano nel confronto.

ETF aggiunti: IS3N (IE00BKM4GZ66, azioni emergenti, accumulazione) ed EUNA (IE00BDBRDM35, obbligazioni globali EUR hedged, accumulazione). EUNL e SXR8 mantenuti. Schede e quotazioni:

- https://www.ishares.com/de/professionelle-anleger/de/literature/fact-sheet/eimi-ishares-core-msci-em-imi-ucits-etf-fund-fact-sheet-en-de.pdf
- https://www.ishares.com/de/privatanleger/de/literature/kiid/eu-priips-ishares-core-global-aggregate-bond-ucits-etf-eur-hedged-acc-ie00bdbrdm35-en.pdf
- https://live.deutsche-boerse.com/en/etf/ishares-core-global-aggregate-bond-ucits-etf-eur-hedged-acc?mic=XETR

Gli storici aggiunti sono scaricati tramite OpenBB/Yahoo, con richiesta e data registrate in cache e manifest; non sono prezzi storici point-in-time. Il vecchio confronto a due ETF resta separato. La scelta dell'universo oggi non certifica assenza di survivorship bias.

Il frontend presenta Portafoglio, Regimi macro (primo mese OOS preselezionato), Statistiche avanzate, Universo ETF e Metodo. Selezione mensile dell'algoritmo di ottimizzazione, onboarding con KID/esposizione e profilazione automatica restano da integrare. L'ottimizzatore attuale è mean–variance con gamma, vincoli e costi.

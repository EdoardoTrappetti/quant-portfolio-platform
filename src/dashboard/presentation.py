"""Plain-language view models for the investment frontend."""
import hashlib
from io import BytesIO
import json
import re
from ..data_collection.etf_universe_pipeline import valid_isin

PROFILES={'prudente':('Preferisco contenere gli sbalzi','Una maggiore attenzione alla stabilità, accettando che il valore possa comunque scendere.'),
 'bilanciato':('Cerco un equilibrio','Un equilibrio tra possibilità di crescita e oscillazioni del valore.'),
 'dinamico':('Accetto oscillazioni più ampie','Una maggiore esposizione alla crescita, con possibili perdite più consistenti.')}
PALETTE=['#7325E8','#B66AF5','#E7A8F5','#F29D82','#98B4E8','#52A9A1','#A39BE6','#EAC784','#8E5BCE','#A2CDAA']

LABELS={'developed_equity':'Azioni dei paesi sviluppati','us_equity':'Azioni degli Stati Uniti','emerging_equity':'Azioni dei paesi emergenti',
'eurozone_government_bonds':'Obbligazioni degli Stati dell’area euro','eur_investment_grade_corporate_bonds':'Obbligazioni di aziende in euro',
'global_equity':'Azioni di tutto il mondo','europe_equity':'Azioni europee','japan_equity':'Azioni giapponesi','china_a_equity':'Azioni cinesi',
'india_equity':'Azioni indiane','canada_equity':'Azioni canadesi','healthcare_equity':'Aziende della salute negli Stati Uniti',
'energy_equity':'Aziende dell’energia negli Stati Uniti','silver':'Argento','oil_wti':'Petrolio','copper':'Rame','gold':'Oro',
'eurozone_inflation_linked_bonds':'Obbligazioni legate all’inflazione','developed_small_cap_equity':'Azioni di aziende più piccole nei paesi sviluppati',
'italy_equity':'Azioni italiane','ai_equity':'Intelligenza artificiale, robotica e automazione','pharma_equity':'Innovazione sanitaria e farmaceutica',
'global_aggregate_bonds_eur_hedged':'Obbligazioni globali con copertura in euro',
'france_equity':'Azioni francesi','australia_equity':'Azioni australiane','mexico_equity':'Azioni messicane',
'technology_equity':'Tecnologia statunitense','nasdaq_equity':'Nasdaq 100 con copertura in euro','semiconductor_equity':'Semiconduttori','clean_mobility_equity':'Mobilità elettrica',
'infrastructure_equity':'Infrastrutture urbane','cybersecurity_equity':'Sicurezza digitale','water_equity':'Aziende del settore idrico',
'us_short_treasury_bonds_eur_hedged':'Titoli di Stato USA a breve con copertura in euro',
'global_inflation_linked_bonds_eur_hedged':'Obbligazioni globali legate all’inflazione con copertura in euro'}
def human_label(exposure,fallback):return LABELS.get(exposure,fallback)

def filter_catalog(data,query):
    """Search public facts only; filtering never changes the chosen investments."""
    import unicodedata
    def fold(text):return ''.join(c for c in unicodedata.normalize('NFKD',str(text).casefold()) if not unicodedata.combining(c))
    words=fold(query or '').split()
    if not data or not words:return data
    def matches(row):
        facts=' '.join(str(row.get(k,'') or '') for k in ('name','ticker','isin','label','exposure'))+' '+str((row.get('description') or {}).get('tracks',''))
        return all(word in fold(facts) for word in words)
    return {**data,'assets':[a for a in data.get('assets',[]) if matches(a)],'catalog_query':str(query)}


def euros(value,decimals=0):
    text=f'{float(value):,.{decimals}f}'.replace(',','_').replace('.',',').replace('_','.')
    return text+' €'

def percent(value):return f'{float(value)*100:.1f}%'.replace('.',',')

def fingerprint(request):return hashlib.sha256(json.dumps(request,sort_keys=True,allow_nan=False).encode()).hexdigest()

def find_isin(pdf):
    if len(pdf)>10_000_000 or not pdf.startswith(b'%PDF'):raise ValueError('Carica un PDF di massimo 10 MB.')
    from pypdf import PdfReader
    reader=PdfReader(BytesIO(pdf))
    if reader.is_encrypted or not 1<=len(reader.pages)<=12:raise ValueError('Il documento non sembra un KID leggibile.')
    values={s for s in re.findall(r'\b[A-Z]{2}[A-Z0-9]{9}\d\b',reader.pages[0].extract_text().upper()) if valid_isin(s)}
    if len(values)!=1:raise ValueError('Non riesco a identificare un solo strumento nel PDF. Controlla che sia il suo KID.')
    return values.pop()

def result_rows(result):
    return [{'Area':human_label(r.get('exposure'),r['label']),'Strumento':r['ticker'],'Nome':r['name'],'Importo':euros(r['amount_eur'],2),'Quota':percent(r['weight'])}
            for r in sorted(result['portfolio'],key=lambda x:-x['weight']) if r['weight']>1e-8]

def summary(result):
    lines=['Io Investo · La tua proposta',f"Data: {result['as_of']}",f"Profilo: {result['profile']['name']}",
        'Una proposta da valutare, nessun acquisto effettuato.','']
    lines += [f"{r['Area']} · {r['Strumento']} · {r['Importo']} · {r['Quota']}" for r in result_rows(result)]
    lines += ['',f"Costi dello scenario: {euros(result['costs']['scenario_trading_cost_eur'],2)}",
        'Importi e costi sono una simulazione: verificare condizioni e prezzi nel conto '+result.get('broker',{}).get('name','del broker selezionato')+'.',
        'I costi di gestione del fondo sono già incorporati nei suoi rendimenti.','Il valore degli investimenti può diminuire. I risultati storici non prevedono quelli futuri.']
    return '\n'.join(lines)+'\n'

def friendly_error(code):
    return {'ALLOCATION_NOT_FEASIBLE':'Con questo importo e queste preferenze non troviamo una proposta che rispetti i vincoli. Puoi ampliare le aree scelte o rivedere importo e profilo.',
      'LEGACY_HOLDINGS_REVIEW':'Una delle tue posizioni non fa più parte del catalogo verificato. Serve valutarla separatamente: non la venderemo né la sostituiremo in automatico.',
      'DATA_REFRESH_REQUIRED':'I dati hanno bisogno di essere aggiornati. La proposta tornerà disponibile dopo i controlli.',
      'RECENT_QUOTES_UNAVAILABLE':'I prezzi recenti non sono disponibili o non hanno superato i controlli. Riprova più tardi.',
      'DATA_CHANGED':'Sono cambiate alcune fonti: stiamo proteggendo la coerenza della proposta. Occorre ripetere i controlli sui dati.',
      'RESTART_REQUIRED':'La configurazione è stata aggiornata. Riapri la pagina per caricare la nuova versione.',
      'EXCLUDED_ASSET':'Questo strumento non è disponibile nel catalogo verificato. Scegli una delle alternative indicate.',
      'KID_REVIEW_REQUIRED':'Il documento ha bisogno di una verifica prima di poter essere usato.'}.get(code,'Controlla i dati inseriti e riprova. Nessun acquisto è stato effettuato.')

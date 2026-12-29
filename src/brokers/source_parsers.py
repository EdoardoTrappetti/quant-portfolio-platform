"""Strict route-specific parsers. Unrecognised semantics never renew a source."""
from datetime import date,timedelta
from decimal import Decimal
from bs4 import BeautifulSoup
import re
from .official_sources import FormatError


def money(value):return str(Decimal(value.replace('.','').replace(',','.')) if ',' in value else Decimal(value))
def flat(value):return [{'fixed_fee':money(value)}]
def one(pattern,text):
 matches=list(re.finditer(pattern,text,re.I|re.S))
 if not matches or len({m.groups() for m in matches})!=1:raise FormatError('missing_or_ambiguous_scoped_fee')
 return matches[0]
def normal(text):return ' '.join(text.replace('\xa0',' ').replace('−','-').split())

def tariff(key,doc):
 if key=='tr_tariff' and doc.raw.lstrip().startswith(b'['):
  # Nuxt's linked public page payload: read labelled price rows, never numeric offsets.
  import json
  data=json.loads(doc.raw)
  def deref(value):
   if not isinstance(value,int) or isinstance(value,bool) or not 0<=value<len(data):raise FormatError('tr_public_payload_reference_invalid')
   return data[value]
  prices=[];order_labels=[]
  for node in data:
   if not isinstance(node,dict) or not {'label','value'}<=set(node):continue
   label=deref(node['label']);value=deref(node['value'])
   if label=='Commissione di regolamento operazione':prices.append(value)
   if label=="Commissione sull'ordine":order_labels.append(value)
  if len(set(prices))!=1 or not order_labels or set(order_labels)!={'Gratis'}:raise FormatError('tr_public_tariff_scope_changed')
  matched=one(r'^([\d.,]+)\s*€$',prices[0]);return {'default':flat(matched[1])}
 text=normal(doc.text());low=text.lower()
 if key=='tr_tariff':
  m=one(r'Commissione di regolamento operazione\s*([\d.,]+)\s*€',text)
  if 'commissione sull' not in low or 'investimenti' not in low:raise FormatError('tr_scope_missing')
  return {'default':flat(m[1])}
 if key=='sc_tariff':
  m=one(r"Costi d.ordine\s*[-–]\s*gettex e Xetra\s+Per operazione\s+([\d.,]+)\s*€",text)
  return {'default':flat(m[1])}
 if key=='directa_tariff':
  m=one(r'Semplice.*?ITALIA\s+MTA.{0,30}?([\d.,]+)\s*€ per ordine eseguito',text)
  if not re.search(r'commissioni doppie per ordini\s*>\s*500[.\s]000',text,re.I):raise FormatError('directa_cap_scope_changed')
  return {'default':flat(m[1])}
 if key=='fineco_trading_tariff':
  if not re.search(r'Foglio informativo\s+conto corrente trading Fineco',text,re.I):raise FormatError('wrong_fineco_account_sheet')
  soup=BeautifulSoup(doc.raw,'html.parser')
  tables=[t for t in soup.find_all('table') if re.search(r'ETF\s*\(\s*Euronext Milan',normal(t.get_text(' ',strip=True)),re.I) and len(t.find_all('table'))==0]
  if len(tables)!=1:raise FormatError('fineco_online_table_changed')
  rows=tables[0].find_all('tr');header=rows[0].find_all(['td','th'],recursive=False)
  columns=[i for i,c in enumerate(header) if re.search(r'ETF\s*\(\s*Euronext Milan',normal(c.get_text(' ',strip=True)),re.I)]
  if len(columns)!=1:raise FormatError('fineco_milan_column_changed')
  column=columns[0]
  standard=[];under=[]
  for row in rows[1:]:
   cells=[normal(c.get_text(' ',strip=True)) for c in row.find_all(['td','th'],recursive=False)]
   if len(cells)<2:continue
   if cells[0]=='Commissioni' and len(cells)>column:standard.append(cells[column])
   if 'Under 30' in cells[0] and len(cells)>column:under.append(cells[column])
  if len(standard)!=1 or len(under)!=1:raise FormatError('fineco_age_rows_changed')
  m=one(r'([\d.,]+)%\s*\(min\.?\s*([\d.,]+)\s*€\s*[-–]\s*max\.?\s*([\d.,]+)\s*€\)',standard[0])
  u=one(r'^([\d.,]+)\s*€$',under[0])
  # This profile also supports EUR ETCs: do not renew them from ETF evidence alone.
  etc=[]
  for table in soup.find_all('table'):
   if table.find_all('table'):continue
   section=None
   for row in table.find_all('tr'):
    cells=[normal(c.get_text(' ',strip=True)) for c in row.find_all(['td','th'],recursive=False)]
    joined=' '.join(cells)
    if 'Mercati Europa e USA' in joined:section='EUR'
    elif 'Mercati Canada' in joined:section='CAD'
    positions=[i for i,c in enumerate(cells) if re.fullmatch(r'ETC\s*[-–]\s*ETN',c)]
    if section=='EUR' and len(positions)==1:
     index=positions[0]
     if len(cells)<=index+2:raise FormatError('fineco_etc_columns_changed')
     curve=one(r'([\d.,]+)%\s*\(min\.?\s*([\d.,]+)\s*€\s*[;–-]\s*max\.?\s*([\d.,]+)\s*€\)',cells[index+1])
     young=one(r'^([\d.,]+)\s*(?:€|euro)(?:\s*\(commissione fissa\))?$',cells[index+2])
     etc.append((tuple(money(curve[j]) for j in (1,2,3)),money(young[1])))
  expected=(tuple(money(m[j]) for j in (1,2,3)),money(u[1]))
  if etc!=[expected]:raise FormatError('fineco_etc_tariff_requires_separate_scope')
  return {'default':[{'percentage_rate':money(m[1]),'minimum_fee':money(m[2]),'maximum_fee':money(m[3])}],'under30':flat(u[1])}
 if key=='fineco_standard_tariff':
  m=one(r'One,?\s*Classic\s+e\s+Max.{0,300}?COMMISSIONI FISSE\s+Fisse da\s+([\d.,]+)\s*€\s+a\s*([\d.,]+)\s*€',text)
  return {'default':flat(m[1])}
 if key.startswith('degiro_') and key.endswith('_tariff'):
  if key=='degiro_custody_tariff' and 'Custody' not in text:raise FormatError('wrong_degiro_account')
  if key=='degiro_tariff' and not all(s in text for s in ('Basic','Active','Trader')):raise FormatError('wrong_degiro_account')
  c=one(r'Core Selection di ETF[\d,\s]*€\s*([\d.,]+)',text)
  s=one(r'Altre borse[\d,\s]*€\s*([\d.,]+)',text)
  h=one(r'si applica una commissione di gestione di\s*([\d.,]+)\s*euro per tutti i prodotti',text)
  if not re.search(r'ETF quotati su Tradegate',text,re.I):raise FormatError('degiro_core_venue_changed')
  return {'core':flat(c[1])+flat(h[1]),'standard':flat(s[1])+flat(h[1])}
 raise FormatError('unsupported_tariff_parser')


def tr_universe(doc):
 if not doc.raw.startswith(b'%PDF'):raise FormatError('tr_list_not_pdf')
 text=doc.text();isins=set(re.findall(r'\b[A-Z]{2}[A-Z0-9]{9}\d\b',text))
 if len(isins)<1000 or not re.search(r'ISIN',text,re.I):raise FormatError('tr_list_incomplete')
 return isins


def directa_universe(doc):
 import json
 rows=json.loads(doc.raw)
 if not isinstance(rows,list) or len(rows)<100 or any(not isinstance(r,dict) or not {'isin','codice','sezione'}<=set(r) for r in rows):raise FormatError('directa_list_incomplete')
 return [{'isin':r['isin'],'ticker':r['codice'],'market_section':r['sezione'],'description':r.get('descrizione'),'currency':'EUR'} for r in rows]


def degiro_universe(doc):
 soup=BeautifulSoup(doc.raw,'html.parser');table=soup.select_one('#core-selection-list')
 if table is None:raise FormatError('degiro_core_table_missing')
 headers=[normal(c.get_text(' ',strip=True)).lower() for c in table.select('thead th')]
 currency_columns=[i for i,h in enumerate(headers) if h in ('valuta','currency')]
 rows=[]
 for row in table.select('tr'):
  cells=[normal(c.get_text(' ',strip=True)) for c in row.select('td')]
  if not cells:continue
  matches=[(i,c) for i,c in enumerate(cells) if re.fullmatch(r'[A-Z]{2}[A-Z0-9]{9}\d',c)]
  currencies=([cells[currency_columns[0]]] if len(currency_columns)==1 and len(cells)>currency_columns[0] else [c for c in cells if c in ('EUR','USD','GBP','CHF','JPY','GBX','SEK','CAD','AUD','NOK','DKK')])
  if len(matches)!=1 or len(currencies)!=1:raise FormatError('degiro_core_row_changed')
  i,isin=matches[0]
  if i+1>=len(cells):raise FormatError('degiro_core_ticker_missing')
  rows.append({'isin':isin,'ticker':cells[i+1],'currency':currencies[0],'name':cells[0]})
 if len(rows)<100 or len({r['isin'] for r in rows})<100:raise FormatError('degiro_core_list_incomplete')
 # Keep multiple currencies per ISIN; never silently choose EUR from another listing.
 return rows


def fineco_universe(doc,known):
 if not doc.raw.startswith(b'%PDF'):raise FormatError('fineco_list_not_pdf')
 text=doc.text()
 if len(set(re.findall(r'\b[A-Z]{2}[A-Z0-9]{9}\d\b',text)))<100:raise FormatError('fineco_list_incomplete')
 headers=list(re.finditer(r'Strumenti\s+(.+?)\s+in promozione dal\s+(\d{2}\.\d{2}\.\d{4})\s+al\s+(\d{2}\.\d{2}\.\d{4})',text,re.I))
 if not headers:raise FormatError('fineco_monthly_scope_missing')
 rows=[];old={r['isin']:r for r in known}
 def day(x):d,m,y=map(int,x.split('.'));return date(y,m,d)
 for i,h in enumerate(headers):
  issuer=next((v for k,v in [('xtrackers','Xtrackers'),('amundi','Amundi'),('ishares','iShares')] if k in h[1].lower()),None)
  if not issuer:continue
  block=text[h.end():headers[i+1].start() if i+1<len(headers) else len(text)]
  for isin in dict.fromkeys(re.findall(r'\b[A-Z]{2}[A-Z0-9]{9}\d\b',block)):
   prior=old.get(isin,{})
   rows.append({**prior,'isin':isin,'issuer':issuer,'currency':prior.get('currency'),
    'list_valid_from':str(day(h[2])),'list_valid_until':str(day(h[3])+timedelta(days=1)),
    'identity_review_required':prior.get('identity_review_required',not bool(prior))})
 return rows


def promotion(doc):
 text=normal(doc.text())
 if not all(s in text.lower() for s in ('acquisto','selezione','conto','fineco')):raise FormatError('fineco_promotion_scope_changed')
 # Use the operative extension clause, not unrelated dates in a footer.
 matches=re.findall(r'(?:prorogata|prorogato|fino)\s+(?:fino\s+)?(?:al\s+)?(\d{1,2})/(\d{1,2})/(\d{4})',text,re.I)
 if not matches:raise FormatError('fineco_promotion_expiry_missing')
 dates={date(int(y),int(m),int(d)) for d,m,y in matches}
 return str(max(dates)+timedelta(days=1))


def account_only(doc):
 text=normal(doc.text()).lower()
 if 'isin' not in text or not any(w in text for w in ('area clienti','conto','piattaforma')):raise FormatError('account_availability_scope_changed')
 return {'coverage':'requires_account_confirmation','public_list_complete':False}

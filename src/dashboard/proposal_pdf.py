"""Branded PDF export from a frozen proposal, never a new allocation or KID fetch."""
from functools import lru_cache
from io import BytesIO
from math import isfinite
from pathlib import Path
from xml.sax.saxutils import escape
from urllib.parse import urlsplit
import json
from reportlab import __file__ as reportlab_file
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT,TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,LongTable,TableStyle,KeepTogether,PageBreak,Flowable
from .presentation import euros,percent,human_label

PURPLE=colors.HexColor('#7255a5');INK=colors.HexColor('#382d40');MUTED=colors.HexColor('#6b5e70');LILAC=colors.HexColor('#f3edf8');LINE=colors.HexColor('#e4dde5');SAGE=colors.HexColor('#567563')

@lru_cache(maxsize=1)
def fonts():
    directory=Path(reportlab_file).parent/'fonts'
    pdfmetrics.registerFont(TTFont('IoInvesto',str(directory/'Vera.ttf')))
    pdfmetrics.registerFont(TTFont('IoInvestoBold',str(directory/'VeraBd.ttf')))
    pdfmetrics.registerFontFamily('IoInvesto',normal='IoInvesto',bold='IoInvestoBold',italic='IoInvesto',boldItalic='IoInvestoBold')


def clean(value):return str(value).replace('\u2011','-').replace('–','-').replace('—','-').replace('\x00','')
def number_percent(value):return 'Non disponibile' if value is None else f'{float(value):.2f}%'.replace('.',',')
def day(value):
    try:return __import__('datetime').date.fromisoformat(str(value)[:10]).strftime('%d/%m/%Y')
    except ValueError:return str(value or 'Non indicata')


def logo(canvas,x,y,size=31):
    canvas.setFillColor(PURPLE);canvas.roundRect(x,y,size,size,9,stroke=0,fill=1)
    points=[(20,5),(24,16),(35,20),(24,24),(20,35),(16,24),(5,20),(16,16)]
    p=canvas.beginPath()
    for i,(a,b) in enumerate(points):
        xx=x+a*size/40;yy=y+(40-b)*size/40
        (p.moveTo if i==0 else p.lineTo)(xx,yy)
    p.close();canvas.setFillColor(colors.white);canvas.drawPath(p,stroke=0,fill=1)
    canvas.setFillColor(PURPLE);canvas.circle(x+size/2,y+size/2,size*.065,stroke=0,fill=1)
    canvas.setFont('IoInvestoBold',20);canvas.setFillColor(INK);canvas.drawString(x+size+11,y+12,'io investo')
    canvas.setFont('IoInvesto',8);canvas.setFillColor(MUTED);canvas.drawString(x+size+12,y,'Trova la tua direzione')


class AllocationBar(Flowable):
    def __init__(self,width,rows):super().__init__();self.width=width;self.height=26;self.rows=rows
    def draw(self):
        palette=['#7255a5','#6e9184','#b4889b','#6f8eab','#b69a62','#8c7c9a','#59877f']
        total=sum(r['weight'] for r in self.rows);x=0
        for i,row in enumerate(self.rows):
            width=self.width*row['weight']/total
            self.canv.setFillColor(colors.HexColor(palette[i%len(palette)]));self.canv.rect(x,5,width,14,stroke=0,fill=1);x+=width


def build_pdf(result,request=None):
    """Use exactly this proposal's fields; costs and KID summaries stay frozen."""
    fonts();request=result.get('preferences') or request or {};rows=[]
    for row in result['portfolio']:
        if any(not isfinite(float(row[k])) or float(row[k])<0 for k in ('weight','amount_eur')):raise ValueError('Invalid proposal allocation')
        if row['weight']>1e-8:rows.append(row)
    rows.sort(key=lambda r:-r['weight'])
    if not rows or sum(r['weight'] for r in rows)>1.00001:raise ValueError('A valid long-only proposal is required')
    output=BytesIO();width=A4[0]-96
    styles={
      'title':ParagraphStyle('Title',fontName='IoInvestoBold',fontSize=26,leading=32,textColor=INK,spaceAfter=12),
      'h2':ParagraphStyle('Section',fontName='IoInvestoBold',fontSize=16,leading=21,textColor=PURPLE,spaceBefore=15,spaceAfter=10),
      'h3':ParagraphStyle('Fund',fontName='IoInvestoBold',fontSize=13,leading=18,textColor=INK,spaceAfter=7),
      'body':ParagraphStyle('Body',fontName='IoInvesto',fontSize=10.5,leading=15,textColor=INK,spaceAfter=8),
      'small':ParagraphStyle('Small',fontName='IoInvesto',fontSize=8.5,leading=12,textColor=MUTED,spaceAfter=5),
      'table':ParagraphStyle('Cell',fontName='IoInvesto',fontSize=9,leading=13,textColor=INK),
      'right':ParagraphStyle('Right',fontName='IoInvesto',fontSize=9,leading=13,textColor=INK,alignment=TA_RIGHT),
      'label':ParagraphStyle('Label',fontName='IoInvesto',fontSize=8.5,leading=12,textColor=MUTED),
    }
    def p(value,style='body',markup=False):return Paragraph(clean(value) if markup else escape(clean(value)),styles[style])
    def table(data,widths,header=False):
        t=LongTable(data,colWidths=widths,repeatRows=1 if header else 0,hAlign='LEFT')
        settings=[('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),10),('RIGHTPADDING',(0,0),(-1,-1),10),('TOPPADDING',(0,0),(-1,-1),9),('BOTTOMPADDING',(0,0),(-1,-1),9),('LINEBELOW',(0,0),(-1,-1),.5,LINE)]
        if header:settings.extend([('BACKGROUND',(0,0),(-1,0),LILAC),('FONTNAME',(0,0),(-1,0),'IoInvestoBold')])
        t.setStyle(TableStyle(settings));return t
    def safe_link(url,label):
        try:valid=urlsplit(url or '').scheme=='https' and bool(urlsplit(url).netloc)
        except ValueError:valid=False
        return p('<link href="'+escape(url,{'"':'&quot;'})+'" color="#7255a5"><u>'+escape(label)+'</u></link>','small',True) if valid else p('Documento ufficiale non disponibile nella proposta.','small')
    def page(canvas,doc):
        canvas.saveState();logo(canvas,48,A4[1]-65)
        canvas.setStrokeColor(LINE);canvas.line(48,A4[1]-82,A4[0]-48,A4[1]-82)
        canvas.setFont('IoInvesto',8);canvas.setFillColor(MUTED)
        canvas.drawString(48,29,'Proposta del '+day(result['as_of'])+' - nessun ordine trasmesso')
        canvas.drawRightString(A4[0]-48,29,'Pagina '+str(doc.page));canvas.restoreState()
    story=[p('La tua proposta di investimento','title'),p('Una distribuzione da valutare con il tuo broker.'),Spacer(1,10)]
    broker=result.get('broker',{});horizon=request.get('horizon_years')
    facts=[('Data della proposta',day(result['as_of'])),('Profilo',result['profile']['name'].capitalize()),('Broker',broker.get('name','Non indicato')),('Piano',broker.get('plan','Non indicato')),('Orizzonte indicato',str(horizon)+' anni' if horizon is not None else 'Non indicato'),('Importo distribuito',euros(sum(r['amount_eur'] for r in rows),2))]
    grid=[]
    for i in range(0,len(facts),2):grid.append([p('<font color="#6b5e70">'+escape(facts[j][0])+'</font><br/><b>'+escape(clean(facts[j][1]))+'</b>','body',True) for j in (i,i+1)])
    story.extend([table(grid,[width/2]*2),p('Come si distribuisce il capitale','h2'),AllocationBar(width,rows)])
    data=[[p('Strumento','table'),p('Quota','table'),p('Importo','table')]]
    for row in rows:
        title='<b>'+escape(row['ticker'])+'</b> - '+escape(row['name'])+'<br/><font color="#6b5e70">'+escape(row['isin'])+'<br/>'+escape(human_label(row.get('exposure'),row['label']))+'</font>'
        data.append([p(title,'table',True),p(percent(row['weight']),'right'),p(euros(row['amount_eur'],2),'right')])
    story.append(table(data,[width-155,58,97],True))
    story.extend([Spacer(1,12),p('La proposta non è un ordine di acquisto. Gli importi sono una simulazione e vanno verificati nel conto del broker.','small'),PageBreak(),p('Costi e condizioni da conoscere','h2')])
    costs=result['costs'];total=costs.get('scenario_trading_cost_eur')
    story.append(p('Costi dello scenario: '+(euros(total,2) if total is not None else 'non disponibili'),'h3'))
    scenario=costs.get('scenario') or {};details=[]
    if scenario.get('fixed_fee_per_order') is not None:details.append('Commissione ipotizzata per ordine: '+euros(scenario['fixed_fee_per_order'],2)+'.')
    if scenario.get('full_bid_ask_spread_bps') is not None:details.append('Differenza ipotizzata tra prezzo di acquisto e di vendita: '+str(scenario['full_bid_ask_spread_bps'])+' punti base.')
    if details:story.append(p(' '.join(details)))
    story.append(p('Il totale dello scenario non certifica il costo complessivo applicato dal broker. Spread, sede, cambio, frazioni, condizioni del conto e imposte possono comportare differenze.'))
    if costs.get('broker_known_fee_subtotal') is not None:story.append(p('Commissioni note secondo il tariffario selezionato: '+euros(costs['broker_known_fee_subtotal'],2)+'. Questo subtotale è distinto dallo scenario e non va sommato automaticamente ad esso.'))
    if broker.get('note'):story.append(p(broker['note']))
    story.append(p('Le spese di gestione e amministrazione dei fondi sono già incorporate nel loro valore e nei rendimenti. Non vengono sottratte una seconda volta. Le stime delle transazioni interne indicate nei KID sono separate dalle commissioni dei tuoi ordini.'))
    story.append(p('Prima di procedere','h2'))
    actions=broker.get('required_actions') or ['Verifica nel tuo conto disponibilità per ISIN, tipo di ordine, eventuali frazioni e costi prima di confermare.']
    for action in actions:story.append(p('- '+action))
    story.append(p('Il valore degli investimenti può diminuire. I risultati storici non sono una garanzia per il futuro.','h3'))
    metadata=result.get('methodology',{})
    if metadata:
        parts=['Il calcolo usa una ricerca approssimata: non certifica un ottimo globale.']
        for field,label in (('model_as_of','Modello'),('price_date','Prezzi')):
            if metadata.get(field):parts.append(label+': '+day(metadata[field])+'.')
        story.append(p(' '.join(parts),'small'))
    story.extend([PageBreak(),p('Gli strumenti della proposta','h2'),p('Le informazioni seguenti riassumono alcuni elementi dei documenti ufficiali. Il KID completo resta il riferimento per caratteristiche, costi e rischi.','small')])
    for row in rows:
        description=row.get('description') or {};kid=row.get('kid_summary') or {};period=kid.get('recommended_holding_period') or {}
        management=row.get('annual_management_administration_percent');internal=row.get('annual_internal_transaction_percent')
        lines=[p(row['ticker'],'h3'),p(row['name']),p(row['isin']+' | '+percent(row['weight'])+' | '+euros(row['amount_eur'],2),'small')]
        if description.get('tracks'):lines.extend([p('Cosa segue','h3'),p(description['tracks'])])
        if description.get('summary'):lines.append(p(description['summary']))
        if description.get('main_risk'):lines.extend([p('Rischi principali','h3'),p(description['main_risk'])])
        score=str(kid['sri'])+' su 7' if kid.get('sri') is not None else 'Dato non disponibile'
        data=[[p('Indicatore di rischio del KID','table'),p(score,'table')],
          [p('Durata raccomandata nel KID','table'),p(period.get('label','Dato non disponibile'),'table')],
          [p('Gestione e amministrazione','table'),p(number_percent(management)+' all’anno','table')],
          [p('Transazioni interne stimate','table'),p(number_percent(internal)+' all’anno' if internal is not None else 'Dato non disponibile','table')]]
        lines.append(table(data,[width*.58,width*.42]))
        if management is not None:lines.append(p('Su 1.000 euro a valore costante, il solo costo annuo di gestione e amministrazione equivale indicativamente a '+euros(float(management)*10,2)+'. È già nel valore del fondo.','small'))
        lines.append(p('La scala del rischio va da 1 a 7. Anche il livello 1 non implica assenza di rischio; la durata raccomandata non garantisce un rendimento.','small'))
        if description.get('distribution_policy')=='Accumulating':lines.append(p('I proventi vengono reinvestiti nel fondo.','small'))
        elif description.get('distribution_policy')=='Distributing':lines.append(p('Lo strumento può distribuire proventi.','small'))
        if description.get('trading_currency'):lines.append(p('Valuta di quotazione: '+description['trading_currency']+'. La quotazione, da sola, non descrive la copertura del rischio di cambio.','small'))
        lines.append(safe_link(row.get('kid_source'),'Apri il KID ufficiale - documento del '+day(row.get('kid_date'))))
        if kid.get('pdf_sha256'):lines.append(p('Documento identificato da SHA-256: '+kid['pdf_sha256'][:16]+'…','small'))
        lines.append(Spacer(1,18));story.append(KeepTogether(lines))
    doc=SimpleDocTemplate(output,pagesize=A4,leftMargin=48,rightMargin=48,topMargin=104,bottomMargin=52,
        title='Io Investo - La tua proposta',author='Io Investo',subject='Allocazione, costi e informazioni essenziali dei KID')
    doc.build(story,onFirstPage=page,onLaterPages=page)
    return output.getvalue()


def main():
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--proposal',type=Path,required=True);p.add_argument('--request',type=Path);p.add_argument('--output',type=Path,default=Path('io_investo_la_tua_proposta.pdf'));a=p.parse_args()
    result=json.loads(a.proposal.read_text());request=json.loads(a.request.read_text()) if a.request else None
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes(build_pdf(result,request));print(a.output.resolve())

if __name__=='__main__':main()

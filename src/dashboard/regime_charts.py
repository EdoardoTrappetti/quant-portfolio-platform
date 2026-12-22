"""Reusable Vega-Altair views of decision-local regime probabilities."""

import altair as alt
import pandas as pd

CLASSIC='#2D4962'
MARKOV='#087F77'
INK='#193447'
MUTED='#607584'
GRID='#E6ECEF'
METHOD_SCALE=alt.Scale(domain=['Classico','Markov'],range=[CLASSIC,MARKOV])


def style(chart):
    return (chart.configure_view(stroke=None)
        .configure_axis(labelColor=MUTED,titleColor=INK,gridColor=GRID,domain=False,
                        labelFontSize=12,titleFontSize=12,labelPadding=9,titlePadding=14)
        .configure_legend(labelColor=INK,labelFontSize=12,title=None,padding=12))


def probability_chart(rows,forecast=False):
    frame=pd.DataFrame(rows)
    states=list(dict.fromkeys(frame['state']))
    frame['accessible']=frame['method']+' · '+frame['state']+': '+frame['label']+' · '+frame['probability_month']
    base=alt.Chart(frame).encode(
        x=alt.X('state:N',sort=states,title=None,axis=alt.Axis(labelAngle=0)),
        y=alt.Y('probability:Q',title='Probabilità',scale=alt.Scale(domain=[0,1]),
                axis=alt.Axis(format='.0%',values=[0,.25,.5,.75,1])),
        description=alt.Description('accessible:N'),
        tooltip=[alt.Tooltip('state:N',title='Stato locale'),alt.Tooltip('method:N',title='Metodo'),
                 alt.Tooltip('label:N',title='Valore esatto'),
                 alt.Tooltip('probability_month:N',title='Mese della probabilità')])
    if forecast:
        chart=base.mark_bar(color=MARKOV,cornerRadiusTopLeft=5,cornerRadiusTopRight=5,size=60)
    else:
        chart=base.mark_bar(cornerRadiusTopLeft=5,cornerRadiusTopRight=5).encode(
            xOffset=alt.XOffset('method:N',sort=['Classico','Markov']),
            color=alt.Color('method:N',scale=METHOD_SCALE,legend=alt.Legend(orient='top',direction='horizontal')))
    return style(chart.properties(height=300))


def transition_chart(rows):
    frame=pd.DataFrame(rows)
    states=list(dict.fromkeys(frame['from_state']))
    frame['cell_label']=[('0%' if p==0 else '<0,1%' if p<.001 else '>99,9%' if p>.999
                          else f'{p*100:.1f}%'.replace('.',',')) for p in frame['probability']]
    base=alt.Chart(frame).encode(
        x=alt.X('to_state:N',sort=states,title='Alla prossima decisione',axis=alt.Axis(labelAngle=0)),
        y=alt.Y('from_state:N',sort=states,title='Dalla decisione corrente'),
        tooltip=[alt.Tooltip('from_state:N',title='Da'),alt.Tooltip('to_state:N',title='A'),
                 alt.Tooltip('label:N',title='Probabilità di transizione')])
    tiles=base.mark_rect(cornerRadius=4).encode(
        color=alt.Color('probability:Q',scale=alt.Scale(domain=[0,1],range=['#EDF5F3',MARKOV]),legend=None))
    labels=base.mark_text(fontSize=13).encode(text='cell_label:N',
        color=alt.condition(alt.datum.probability>.5,alt.value('#FFFFFF'),alt.value(INK)))
    return style((tiles+labels).properties(height=285))


def history_chart(rows,gaps,selected_month):
    frame=pd.DataFrame(rows)
    base=alt.Chart(frame).encode(x=alt.X('date:T',title=None,axis=alt.Axis(format='%b %Y',labelAngle=0,tickCount=6)),
        y=alt.Y('probability:Q',title='Probabilità prevalente',scale=alt.Scale(domain=[0,1]),
                axis=alt.Axis(format='.0%',values=[0,.25,.5,.75,1])),
        color=alt.Color('method:N',scale=METHOD_SCALE,legend=alt.Legend(orient='top')),
        detail=alt.Detail('segment:N'))
    valid=base.transform_filter('isValid(datum.probability)')
    lines=valid.mark_line(strokeWidth=2.3).encode(
        strokeDash=alt.StrokeDash('method:N',scale=alt.Scale(domain=['Classico','Markov'],range=[[1,0],[5,3]]),legend=None))
    points=valid.mark_point(filled=True,size=45).encode(
        shape=alt.Shape('method:N',scale=alt.Scale(domain=['Classico','Markov'],range=['circle','diamond']),legend=None),
        tooltip=[alt.Tooltip('month:N',title='Decisione'),alt.Tooltip('method:N',title='Metodo'),
                 alt.Tooltip('label:N',title='Probabilità prevalente'),
                 alt.Tooltip('states:Q',title='Numero di regimi del mese')])
    layers=[]
    if gaps:
        layers.append(alt.Chart(pd.DataFrame(gaps)).mark_rect(color='#CBD5DB',opacity=.35).encode(x='start:T',x2='end:T'))
    layers.extend([lines,points,alt.Chart(pd.DataFrame([{'selected':selected_month+'-01'}]))
                  .mark_rule(color=INK,strokeWidth=1,opacity=.45).encode(x='selected:T')])
    return style(alt.layer(*layers).properties(height=255))

"""Local JSON API for the investment frontend; Python standard library only."""
import argparse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from threading import BoundedSemaphore
from urllib.parse import urlparse,parse_qs
from .service import InvestmentService,ServiceError

SCHEMA={'type':'object','additionalProperties':False,'required':['mode'],'properties':{
 'mode':{'enum':['new','existing']},'profile':{'enum':['prudente','bilanciato','dinamico'],'default':'bilanciato'},
 'capital':{'type':'number','exclusiveMinimum':0},'contribution':{'type':'number','minimum':0},
 'account':{'type':'object','required':['currency','cash','positions'],'additionalProperties':False,'properties':{'currency':{'const':'EUR'},'cash':{'type':'number','minimum':0},'positions':{'type':'object','additionalProperties':{'type':'number','minimum':0}}}},
 'broker_profile':{'enum':['trade_republic','scalable_free_gettex','directa_semplice']},
 'confirmed_asset_ids':{'type':'array','uniqueItems':True,'items':{'type':'string'}},
 'asset_ids':{'type':'array','minItems':1,'maxItems':50,'items':{'type':'string'}},
 'exposures':{'type':'array','minItems':1,'maxItems':50,'items':{'type':'string'}},
 'gamma':{'type':['number','null'],'exclusiveMinimum':0},'remove_etf_cap':{'type':'boolean','default':False},'account_terms_confirmed':{'type':'boolean','default':False},'max_weight':{'type':'number','exclusiveMinimum':0,'maximum':1,'default':.65},
 'horizon_years':{'type':'number','exclusiveMinimum':0,'maximum':50},'inflation':{'type':['number','null'],'exclusiveMinimum':-1},
 'window':{'enum':['rolling','expanding']},'dynamics':{'enum':['independent','markov']}},
 'oneOf':[{'properties':{'mode':{'const':'new'}},'required':['capital'],'not':{'required':['account']}},
          {'properties':{'mode':{'const':'existing'}},'required':['account'],'not':{'required':['capital']}}],
 'not':{'required':['asset_ids','exposures']}}

def openapi():
    paths={}
    for path in ('/health','/v1/readiness','/v1/catalog','/v1/profiles','/v1/allocations/{id}','/v1/allocations/{id}/advanced','/v1/allocations/{id}/performance','/v1/allocations/{id}/transactions','/v1/performance'):
        parameters=[]
        if '{id}' in path:parameters=[{'name':'id','in':'path','required':True,'schema':{'type':'string','pattern':'^[a-f0-9]{32}$'}}]
        if path=='/v1/performance':parameters=[{'name':'case','in':'query','required':False,'schema':{'type':'string'}}]
        paths[path]={'get':{'parameters':parameters,'responses':{'200':{'description':'Versioned JSON payload'},'503':{'description':'Data must be refreshed'}}}}
    for path,schema in [('/v1/allocations',SCHEMA),('/v1/kids/inspect',{'type':'object','required':['isin','pdf_base64'],'additionalProperties':False,'properties':{'isin':{'type':'string','pattern':'^[A-Z]{2}[A-Z0-9]{9}[0-9]$'},'pdf_base64':{'type':'string','contentEncoding':'base64'}}})]:
        paths[path]={'post':{'requestBody':{'required':True,'content':{'application/json':{'schema':schema}}},'responses':{'200':{'description':'Proposal or document inspection'},'409':{'description':'Infeasible allocation or holdings migration required'},'422':{'description':'Invalid input'},'429':{'description':'Calculation already running'},'503':{'description':'Data must be refreshed'}}}}
    return {'openapi':'3.1.0','info':{'title':'Quant Portfolio Planning API','version':'1.0.0'},'paths':paths}

def handler(service,origins=()):
    gate=BoundedSemaphore(1)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,status,payload):
            encoded=json.dumps(payload,ensure_ascii=False,allow_nan=False).encode();self.send_response(status)
            self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(encoded)));self.send_header('Cache-Control','no-store')
            origin=self.headers.get('Origin')
            if origin in origins:self.send_header('Access-Control-Allow-Origin',origin);self.send_header('Vary','Origin')
            self.end_headers();self.wfile.write(encoded)
        def allowed_origin(self):
            origin=self.headers.get('Origin')
            if origin and origin not in origins:raise ServiceError(403,'ORIGIN_NOT_ALLOWED','Origine non abilitata.')
        def do_OPTIONS(self):
            try:
                self.allowed_origin();self.send_response(204)
                if self.headers.get('Origin') in origins:self.send_header('Access-Control-Allow-Origin',self.headers['Origin'])
                self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS');self.send_header('Access-Control-Allow-Headers','Content-Type');self.end_headers()
            except ServiceError as exc:self.reply(exc.status,exc.payload())
        def do_GET(self):
            locked=False
            try:
                self.allowed_origin();parsed=urlparse(self.path);path=parsed.path.rstrip('/')
                if path=='/health':result={'schema_version':1,'status':'ok','service':'investment_planning','broker_orders_enabled':False}
                elif path=='/openapi.json':result=openapi()
                elif path=='/v1/readiness':
                    r=service.readiness();result={'schema_version':1,'status':r['status'],'generated_at':r['generated_at'],'assets':len(r['assets']),'broker_execution_ready':False,'warnings':r['warnings']}
                elif path=='/v1/catalog':result=service.public_catalog()
                elif path=='/v1/profiles':result=service.profiles()
                elif path=='/v1/performance':result=service.performance(parse_qs(parsed.query).get('case',[None])[0])
                elif path.startswith('/v1/allocations/'):
                    parts=path.split('/')
                    if len(parts) not in (4,5) or (len(parts)==5 and parts[4] not in ('advanced','performance','transactions')):raise ServiceError(404,'NOT_FOUND','Risorsa non trovata.')
                    if len(parts)==5 and parts[4] in ('performance','transactions'):
                        locked=gate.acquire(blocking=False)
                        if not locked:raise ServiceError(429,'BUSY','Calcolo in corso: riprovare tra poco.')
                        result=service.proposal_performance(parts[3]) if parts[4]=='performance' else service.proposal_transactions(parts[3])
                    else:result=service.allocation(parts[3],advanced=len(parts)==5)
                else:raise ServiceError(404,'NOT_FOUND','Risorsa non trovata.')
                self.reply(200,result)
            except ServiceError as exc:self.reply(exc.status,exc.payload())
            except (OSError,ValueError,TypeError,KeyError,ArithmeticError,RuntimeError) as exc:self.reply(503,ServiceError(503,'DATA_UNAVAILABLE','Dati non disponibili; ripetere i controlli del backend.').payload())
            finally:
                if locked:gate.release()
        def do_POST(self):
            locked=False
            try:
                self.allowed_origin();path=urlparse(self.path).path.rstrip('/')
                if path not in ('/v1/allocations','/v1/kids/inspect'):raise ServiceError(404,'NOT_FOUND','Risorsa non trovata.')
                if self.headers.get_content_type()!='application/json':raise ServiceError(415,'JSON_REQUIRED','Inviare un oggetto JSON.')
                if 'Content-Length' not in self.headers:raise ServiceError(411,'LENGTH_REQUIRED','Lunghezza richiesta.')
                try:size=int(self.headers['Content-Length'])
                except ValueError:raise ServiceError(422,'INVALID_INPUT','Lunghezza non valida.')
                limit=16_000_000 if path.endswith('/inspect') else 65536
                if not 0<size<=limit:raise ServiceError(413,'REQUEST_TOO_LARGE','Richiesta troppo grande o vuota.')
                def invalid(value):raise ValueError('Non-finite JSON value')
                def unique(pairs):
                    result={}
                    for key,value in pairs:
                        if key in result:raise ValueError('Duplicate JSON field')
                        result[key]=value
                    return result
                try:body=json.loads(self.rfile.read(size),parse_constant=invalid,object_pairs_hook=unique)
                except (ValueError,UnicodeDecodeError):raise ServiceError(422,'INVALID_JSON','JSON non valido.')
                locked=gate.acquire(blocking=False)
                if not locked:raise ServiceError(429,'BUSY','Calcolo in corso: riprovare tra poco.')
                result=service.plan(body) if path=='/v1/allocations' else service.inspect_kid(body);self.reply(200,result)
            except ServiceError as exc:self.reply(exc.status,exc.payload())
            except (OSError,ValueError,TypeError,KeyError,ArithmeticError,RuntimeError):self.reply(503,ServiceError(503,'DATA_UNAVAILABLE','Impossibile completare la richiesta: verificare i dati.').payload())
            finally:
                if locked:gate.release()
    return Handler

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--port',type=int,default=8013);p.add_argument('--allow-origin',action='append',default=[]);a=p.parse_args()
    if not 1<=a.port<=65535:p.error('Invalid port')
    service=InvestmentService();service.readiness();server=ThreadingHTTPServer(('127.0.0.1',a.port),handler(service,set(a.allow_origin)))
    print(f'Backend pronto: http://127.0.0.1:{a.port}/health',flush=True)
    print(f'Contratto API: http://127.0.0.1:{a.port}/openapi.json',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()

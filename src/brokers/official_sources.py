"""Bounded acquisition of public broker documents; no login or challenge bypass."""
from dataclasses import dataclass
import hashlib
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse,urljoin
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

HOSTS={'traderepublic.com','support.traderepublic.com','assets.traderepublic.com',
 'it.scalable.capital','help.scalable.capital','www.directa.it','finecobank.com','www.finecobank.com',
 'it.finecobank.com','finecobank.it','www.finecobank.it','help.finecobank.com','landing.finecobank.com',
 'images.fineco.it','images.finecobank.com','www.degiro.it','degiro.it'}
MAX_BYTES=20_000_000

class FormatError(ValueError):pass
class FetchError(ValueError):pass


def official(url):
 p=urlparse(url)
 if p.scheme!='https' or p.hostname not in HOSTS or p.username or p.password or p.port not in (None,443):
  raise FetchError('unapproved_official_source')
 return url


@dataclass
class Document:
 url:str
 raw:bytes
 method:str='public_https'
 data_source:str|None=None
 @property
 def sha(self):return hashlib.sha256(self.raw).hexdigest()
 def text(self):
  if self.raw.startswith(b'%PDF'):
   reader=PdfReader(BytesIO(self.raw))
   if reader.is_encrypted or not 1<=len(reader.pages)<=1000:raise FormatError('invalid_pdf')
   return '\n'.join(page.extract_text() or '' for page in reader.pages)
  soup=BeautifulSoup(self.raw,'html.parser')
  for el in soup(['script','style','noscript']):el.decompose()
  return ' '.join(soup.get_text(' ',strip=True).split())


class Fetcher:
 def __init__(self,*,browser=False,session=None):self.browser=browser;self.session=session or requests
 def get(self,url,*,render=False):
  official(url)
  if render:return self.render(url)
  for _ in range(6):
   with self.session.get(url,timeout=(10,35),allow_redirects=False,stream=True) as response:
    if response.status_code in (301,302,303,307,308):url=official(urljoin(url,response.headers['Location']));continue
    response.raise_for_status();chunks=[];size=0
    for chunk in response.iter_content(65536):
     size+=len(chunk)
     if size>MAX_BYTES:raise FetchError('document_too_large')
     chunks.append(chunk)
    raw=b''.join(chunks)
    if urlparse(url).hostname=='traderepublic.com' and 'openModal=pricing-scheme' in url:
     soup=BeautifulSoup(raw,'html.parser')
     links=[urljoin(url,node.get('src') or node.get('href')) for node in soup.select('script[src],link[href]') if '_payload.json' in (node.get('src') or node.get('href',''))]
     links=[link for link in links if urlparse(link).path=='/it-it/_payload.json']
     if len(set(links))==1:
      published=self.get(links[0]);return Document(url,published.raw,'public_linked_page_data',published.url)
    return Document(url,raw)
  raise FetchError('too_many_redirects')
 def render(self,url):
  if not self.browser:raise FetchError('browser_unavailable')
  from playwright.sync_api import sync_playwright,Error
  with sync_playwright() as pw:
   browser=pw.chromium.launch(headless=True)
   try:
    context=browser.new_context(accept_downloads=True);page=context.new_page();downloads=[]
    page.on('download',lambda d:downloads.append(d))
    # Only public official document navigations; no credentials, CAPTCHA or stealth.
    context.route('**/*',lambda route:route.abort() if route.request.is_navigation_request() and urlparse(route.request.url).hostname not in HOSTS else route.continue_())
    response=None
    if urlparse(url).path.lower().endswith('.pdf'):
     # Chromium downloads PDFs in headless mode; capture the download before navigation.
     with page.expect_download(timeout=40000) as pending:
      try:page.goto(official(url),wait_until='commit',timeout=35000)
      except Error:pass
     download=pending.value;data=Path(download.path()).read_bytes();final=official(download.url)
    else:
     try:
      response=page.goto(official(url),wait_until='domcontentloaded',timeout=35000)
      try:page.wait_for_load_state('networkidle',timeout=8000)
      except Error:pass
      if 'openModal=pricing-scheme' in url:
       target=page.get_by_text('Commissione di regolamento operazione',exact=False).first
       if not target.is_visible():
        page.get_by_text('Listino prezzi',exact=True).first.click(timeout=10000)
       target.wait_for(state='attached',timeout=15000)
      if '/etf-core-selection' in url:page.locator('#core-selection-list td').first.wait_for(state='attached',timeout=15000)
     except Error:raise FetchError('public_browser_navigation_failed')
     final=official(page.url)
     if response is None or response.status>=400:raise FetchError('official_browser_http_error')
     data=page.content().encode()
    if len(data)>MAX_BYTES:raise FetchError('document_too_large')
    return Document(final,data,'public_browser_render')
   finally:browser.close()

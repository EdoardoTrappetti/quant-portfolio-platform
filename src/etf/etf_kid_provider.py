"""Discover PRIIPs KIDs from the official iShares Italy product directory."""

import json
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import requests

ORIGIN = "https://www.ishares.com"
ROOT = "/it/investitore-privato/it"
FEED = f"{ORIGIN}{ROOT}/product-screener/product-screener-v3.1.jsn"
FEED_CONFIG = (
    "/templatedata/config/product-screener-v3/data/it/it/product-screener/"
    "ishares-product-screener-backend-config"
)
SITE_PARAMS = {"siteEntryPassthrough": "true", "switchLocale": "y"}
MAX_RESPONSE_BYTES = 12 * 1024 * 1024


class KIDSourceError(LookupError):
    """No official, usable KID source was found."""


def _official(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc == "www.ishares.com"


def fetch(url, *, params=None):
    """Read a bounded response. Every redirect must stay on the issuer domain."""
    with requests.Session() as session:
        for _ in range(4):
            if not _official(url):
                raise KIDSourceError("URL is outside the official iShares domain")
            with session.get(
                url, params=params, timeout=(8, 20), allow_redirects=False, stream=True,
            ) as response:
                if response.is_redirect:
                    url = urljoin(response.url, response.headers["Location"])
                    params = None
                    continue
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    data.extend(chunk)
                    if len(data) > MAX_RESPONSE_BYTES:
                        raise KIDSourceError("Issuer response exceeds the size limit")
                return response.url, bytes(data)
    raise KIDSourceError("Too many redirects from the issuer")


class _Links(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.hrefs = []
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        href = dict(attrs).get("href")
        if tag == "a" and href:
            self.hrefs.append(href)


class ISharesKIDProvider:
    def __init__(self, download=fetch):
        self.download = download

    def load_products(self):
        _, data = self.download(FEED, params={**SITE_PARAMS, "dcrPath": FEED_CONFIG})
        feed = json.loads(data)
        if not isinstance(feed, dict):
            raise KIDSourceError("Unexpected iShares product index")
        products = {}
        for item in feed.values():
            if not isinstance(item, dict):
                continue
            isin, path = item.get("isin"), item.get("productPageUrl")
            if isinstance(isin, str) and isinstance(path, str) and path.startswith(ROOT + "/"):
                products.setdefault(isin.upper(), set()).add(path)
        if not products:
            raise KIDSourceError("No ISINs found in the iShares product index")
        return products

    def download_kid(self, isin, paths):
        if not paths:
            raise KIDSourceError("ISIN absent from the iShares Italy product index")
        if len(paths) != 1:
            raise KIDSourceError("More than one iShares product page matches the ISIN")

        product_url = urljoin(ORIGIN, next(iter(paths)))
        page_url, data = self.download(product_url, params=SITE_PARAMS)
        page = data.decode("utf-8", errors="replace")
        ajax = re.search(r"""\bproductLiteratureUrl\s*=\s*["']([^"']+)""", page)
        if ajax:
            page_url, data = self.download(
                urljoin(page_url, ajax[1]), params={**SITE_PARAMS, "action": "ajax"},
            )
            page = data.decode("utf-8", errors="replace")

        candidates = set()
        for href in _Links(page).hrefs:
            url = urljoin(page_url, href)
            path = urlsplit(url).path.lower()
            if (_official(url) and "/literature/kiid/" in path and "priips" in path
                    and path.endswith(f"-{isin.lower()}-it.pdf")):
                candidates.add(url)
        if len(candidates) != 1:
            raise KIDSourceError(f"Expected one Italian PRIIPs KID link, found {len(candidates)}")
        url = candidates.pop()
        source, pdf = self.download(url, params=SITE_PARAMS)
        if not pdf.startswith(b"%PDF-"):
            raise KIDSourceError("Issuer link did not return a PDF")
        return source, pdf

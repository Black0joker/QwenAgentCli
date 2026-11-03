"""Web tools: DuckDuckGo search fallback and raw page fetch."""
from __future__ import annotations

from html.parser import HTMLParser

import requests

from app.agent._base import _CERT_PATH
from app.agent.logger import Logger

class _DDGParser(HTMLParser):
    """Reusable DuckDuckGo HTML parser. Defined at module level to avoid
    redefining the class on every google_web_search call."""
    def __init__(self):
        super().__init__()
        self.results = []
        self.in_result = False
        self.current = {}

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if tag == 'a' and 'result__a' in attrs_dict.get('class', ''):
            self.in_result = True
            self.current = {'url': attrs_dict.get('href', ''), 'title': '', 'snippet': ''}

    def handle_data(self, data):
        if self.in_result and self.current:
            self.current['title'] += data.strip()

    def handle_endtag(self, tag):
        if tag == 'a' and self.in_result:
            self.in_result = False
            if self.current.get('url'):
                self.results.append(self.current)


def _handle_google_web_search(arguments: dict) -> dict:
    try:
        query = arguments['query']
        # Use DuckDuckGo HTML search as fallback (no API key needed)
        search_url = f"https://html.duckduckgo.com/html/?q={requests.utils.quote(query)}"
        resp = requests.get(search_url, timeout=30, headers={'User-Agent': 'Mozilla/5.0'}, verify=_CERT_PATH)
        results = []
        # Simple parsing of DDG HTML results - parser class defined at module level for reuse
        parser = _DDGParser()
        parser.feed(resp.text)
        results = [{'title': r['title'], 'url': r['url'], 'snippet': ''} for r in parser.results[:10]]
        return {
            "status": "success",
            "tool": "google_web_search",
            "result": {
                "results": results
            }
        }
    except Exception as e:
        Logger.error(f"Tool 'google_web_search' failed: {e}")
        return {
            "status": "error",
            "tool": "google_web_search",
            "result": {
                "error_msg": str(e)
            }
        }


def _handle_web_fetch(arguments: dict) -> dict:
    try:
        resp = requests.get(arguments['url'], timeout=30, verify=_CERT_PATH)
        return {
            "status": "success",
            "tool": "web_fetch",
            "result": {
                # NOTE: returned untruncated; callers must handle large pages.
                "content": resp.text,
                "status_code": resp.status_code
            }
        }
    except Exception as e:
        Logger.error(f"Tool 'web_fetch' failed: {e}")
        return {
            "status": "error",
            "tool": "web_fetch",
            "result": {
                "error_msg": str(e)
            }
        }

"""Read a shop page without a browser: one HTTP GET, structured data and text from the HTML.

Most shops put the product's price in JSON-LD or `product:` meta tags in the HTML they send, so a plain
download is enough and costs a fraction of a browser tab. The result has the same shape as
browser.Browser.page(): url, title, h1, text, ld, meta, kb, captcha. Callers fall back to the browser when
the page is blocked, needs JavaScript, or holds no priced product.
"""

from __future__ import annotations

import gzip
import json
import re
import urllib.error
import urllib.request
import zlib
from html.parser import HTMLParser

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
TIMEOUT = 15
MAX_BYTES = 4 * 1024 * 1024
TEXT_LIMIT = 60000
BLOCKED = re.compile(r"captcha|are you a robot|nie jesteś robotem|potwierdź, że jesteś człowiekiem|"
                     r"access denied|attention required|just a moment|zostałeś zablokowany|you have been blocked|"
                     r"captcha-delivery\.com", re.IGNORECASE)


class PageUnavailable(RuntimeError):
    pass


class _Reader(HTMLParser):
    """Collects JSON-LD blocks, meta tags, the title, h1 headings and the visible text."""

    SKIP = {"script", "style", "noscript", "svg", "template", "head"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ld: list = []
        self.meta: dict[str, str] = {}
        self.title = ""
        self.h1: list[str] = []
        self.text: list[str] = []
        self._stack: list[str] = []
        self._ld_buffer: list[str] | None = None
        self._title_buffer: list[str] | None = None
        self._h1_buffer: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and (attrs.get("type") or "").lower() == "application/ld+json":
            self._ld_buffer = []
        if tag == "meta":
            key = attrs.get("property") or attrs.get("itemprop") or attrs.get("name")
            if key and attrs.get("content") is not None and (key.startswith(("product:", "og:")) or "itemprop" in attrs):
                self.meta[key] = attrs["content"]
        if tag == "title":
            self._title_buffer = []
        if tag == "h1":
            self._h1_buffer = []
        if tag in ("br", "p", "div", "li", "tr", "h1", "h2", "h3", "section", "span"):
            self.text.append("\n" if tag != "span" else " ")
        if tag not in ("meta", "link", "br", "img", "input", "hr"):
            self._stack.append(tag)

    def handle_endtag(self, tag):
        if tag == "script" and self._ld_buffer is not None:
            try:
                self.ld.append(json.loads("".join(self._ld_buffer)))
            except json.JSONDecodeError:
                pass
            self._ld_buffer = None
        if tag == "title" and self._title_buffer is not None:
            self.title = " ".join("".join(self._title_buffer).split())
            self._title_buffer = None
        if tag == "h1" and self._h1_buffer is not None:
            heading = " ".join("".join(self._h1_buffer).split())
            if heading:
                self.h1.append(heading)
            self._h1_buffer = None
        if tag in self._stack:
            while self._stack and self._stack.pop() != tag:
                pass

    def handle_data(self, data):
        if self._ld_buffer is not None:
            self._ld_buffer.append(data)
            return
        if self._title_buffer is not None:
            self._title_buffer.append(data)
        if self._h1_buffer is not None:
            self._h1_buffer.append(data)
        if not any(tag in self.SKIP for tag in self._stack):
            self.text.append(data)


def fetch(url: str) -> dict:
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "pl-PL,pl;q=0.9", "Accept-Encoding": "gzip, deflate"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_BYTES)
            final_url = response.geturl()
            encoding = (response.headers.get("Content-Encoding") or "").lower()
            charset = response.headers.get_content_charset() or "utf-8"
            kind = response.headers.get_content_type()
    except urllib.error.HTTPError as error:
        raise PageUnavailable(f"HTTP {error.code}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise PageUnavailable(str(error)[:120]) from error
    size_kb = len(raw) / 1024
    if encoding == "gzip":
        raw = gzip.decompress(raw)
    elif encoding == "deflate":
        raw = zlib.decompress(raw)
    if kind not in ("text/html", "application/xhtml+xml"):
        raise PageUnavailable(f"not a page ({kind})")
    html = raw.decode(charset, errors="replace")
    reader = _Reader()
    reader.feed(html)
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(reader.text))
    text = re.sub(r"\n\s*\n+", "\n", text).strip()[:TEXT_LIMIT]
    blocked = bool(BLOCKED.search(reader.title)) or (len(text) < 400 and bool(BLOCKED.search(text)))
    return {"url": final_url, "title": reader.title, "h1": reader.h1[:3], "text": text, "ld": reader.ld,
            "meta": reader.meta, "kb": size_kb, "captcha": blocked}

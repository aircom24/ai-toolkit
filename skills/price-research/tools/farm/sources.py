"""Where offers come from. A source finds candidate links for a phrase and reads one page.

`SampleSource` reads sample_offers.json (no network); `live.GoogleShoppingSource` searches Google
Shopping and reads real shop pages with the farm's own Chrome.
"""

from __future__ import annotations

import json
from pathlib import Path

SAMPLE_FILE = Path(__file__).with_name("sample_offers.json")


class SourceNotSupported(RuntimeError):
    pass


class CaptchaRequired(RuntimeError):
    def __init__(self, url: str):
        super().__init__(url)
        self.url = url


class SiteBlocked(RuntimeError):
    """A shop answered with a ban page (DataDome's "Zostałeś zablokowany", Cloudflare's "you have been blocked"):
    there is no test to solve, so the shop is skipped for the rest of the run and never shown to the user."""

    def __init__(self, url: str):
        super().__init__(url)
        self.url = url


class SampleSource:
    name = "sample"
    label = "dane testowe (sample_offers.json)"

    def __init__(self, path: Path = SAMPLE_FILE):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.categories: dict[str, list[str]] = data["categories"]
        self.offers: list[dict] = data["offers"]
        self.solved: set[str] = set()

    def category_of(self, phrase: str) -> str | None:
        text = f" {phrase.lower()} "
        scores = {name: sum(word in text for word in words) for name, words in self.categories.items()}
        best = max(scores, key=scores.get)
        return best if scores[best] else None

    def search(self, phrase: str, category: str) -> list[dict]:
        """Candidate links: {url, shop, title}. Order is the search engine's."""
        return [{"url": o["url"], "shop": o["shop"], "title": o["title"]}
                for o in self.offers if o["category"] == category]

    def mark_solved(self, url: str) -> None:
        self.solved.add(url)

    def fetch(self, url: str) -> dict:
        """The page as text facts, never raw HTML: title, variants, banner text, delivery terms."""
        for offer in self.offers:
            if offer["url"] == url:
                if offer.get("captcha") and url not in self.solved:
                    raise CaptchaRequired(url)
                return {key: value for key, value in offer.items() if key != "captcha"}
        raise KeyError(url)

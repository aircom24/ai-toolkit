"""URL normalization and hashing, so the farm never opens the same page twice.

A link is normalized before every request: scheme and host are lowercased, `www.` is dropped,
tracking parameters (utm_*, gclid, fbclid, msclkid ...) and the fragment are removed and the
remaining query parameters are sorted. `url_hash` is the SHA-256 of the normalized form.
"""

from __future__ import annotations

import hashlib
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = {"gclid", "gbraid", "wbraid", "fbclid", "msclkid", "yclid", "dclid", "srsltid",
                   "ref", "ref_src", "_ga", "mc_cid", "mc_eid", "igshid"}


TRACKING_PREFIXES = ("utm_", "af_", "att_", "gad_", "pk_", "hsa_", "mtm_", "ir_", "_ga", "mc_")


def is_tracking(key: str) -> bool:
    key = key.lower()
    return key.startswith(TRACKING_PREFIXES) or key in TRACKING_PARAMS


def normalize_url(raw: str) -> str:
    parts = urlsplit(raw.strip())
    scheme = (parts.scheme or "https").lower()
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if host.endswith(":443") and scheme == "https":
        host = host[:-4]
    path = parts.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not is_tracking(k))
    return urlunsplit((scheme, host, path, urlencode(query), ""))


def url_hash(raw: str) -> str:
    return hashlib.sha256(normalize_url(raw).encode("utf-8")).hexdigest()


def domain_of(raw: str) -> str:
    return urlsplit(normalize_url(raw)).netloc

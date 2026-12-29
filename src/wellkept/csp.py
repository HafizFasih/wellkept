"""Content-Security-Policy: what the browser lets a page of the dashboard run and load.

Chat text is untrusted and shown as text (web/src/components/Markdown.tsx). This is the second layer: if
that ever failed, nothing in it could run, and nothing could be sent anywhere but to us. Next.js puts
small scripts into each page; those are allowed by their hash, page by page, so 'unsafe-inline' isn't needed."""

import base64
import hashlib
import re
from pathlib import Path

from fastapi.staticfiles import StaticFiles

HEADER = "content-security-policy"
NOTHING = "default-src 'none'; frame-ancestors 'none'"  # for all that is no page: security.py adds it
# Styles may be inline: without a script and with pictures and fonts only from us, they can't send anything out.
PAGE = "default-src 'none'; script-src {scripts}; style-src 'self' 'unsafe-inline'; img-src 'self'; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
_INLINE = re.compile(r"<script(?![^>]*\ssrc=)[^>]*>(.*?)</script>", re.DOTALL)


def policy(html: str) -> str:
    hashes = [f"'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'" for s in _INLINE.findall(html)]
    return PAGE.format(scripts=" ".join(["'self'", *dict.fromkeys(hashes)]))


class Dashboard(StaticFiles):
    """The built dashboard: each page with the policy for its own scripts."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        file = str(getattr(response, "path", ""))  # also the 404 page
        if file.endswith(".html"):
            response.headers[HEADER] = policy(Path(file).read_bytes().decode())  # read each time: a new build has new scripts
        return response

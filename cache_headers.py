"""Browser caching of the tiles whose content changes: sea ice chart and avalanche forecast.

MapProxy 8.1.1 sends the same ETag, md5("NoneNone"), for every Redis-cached tile and lets
browsers keep a tile for 72 hours. A browser therefore kept an old tile, and was answered
"304 Not Modified" when it asked again. For these layers the browser must ask on every use,
and gets a 304 only when the image is byte for byte the one it already has.

The legends of the same layers are static files: see the route in uwsgi.ini.default.
"""

import hashlib
import re

VOLATILE_TILES = re.compile(
    r"^/(wmts|tiles|tms)(/1\.0\.0)?/(met_icechart|avalanche-forecast-[01])/"
)
CACHE_CONTROL = "public, no-cache"
# Headers of MapProxy that this module sets or must not pass on
REPLACED_HEADERS = {"cache-control", "etag", "last-modified", "expires", "pragma"}


def _without(headers, names):
    return [(name, value) for name, value in headers if name.lower() not in names]


def _matches(if_none_match, etag):
    # A proxy that compresses a response marks its ETag as weak (W/)
    return etag in (tag.strip().removeprefix("W/") for tag in if_none_match.split(","))


def browser_cache_headers(app):
    """Wrap the MapProxy WSGI application."""

    def middleware(environ, start_response):
        if not VOLATILE_TILES.match(environ.get("PATH_INFO", "")):
            return app(environ, start_response)

        # MapProxy must not compare the browser's validators: its own would match
        environ = dict(environ)
        if_none_match = environ.pop("HTTP_IF_NONE_MATCH", "")
        environ.pop("HTTP_IF_MODIFIED_SINCE", None)
        # The body is read here to hash it, so it must be an iterable
        environ.pop("wsgi.file_wrapper", None)

        upstream = {}

        def capture(status, headers, exc_info=None):
            upstream.update(status=status, headers=headers)

        result = app(environ, capture)
        try:
            body = b"".join(result)
        finally:
            if hasattr(result, "close"):
                result.close()

        status, headers = upstream["status"], upstream["headers"]
        # Errors, and images MapProxy itself marks as not cacheable, are not kept at all
        no_store = not status.startswith("200") or any(
            name.lower() == "cache-control" and "no-store" in value
            for name, value in headers
        )
        headers = _without(headers, REPLACED_HEADERS)
        if no_store:
            start_response(status, [*headers, ("Cache-Control", "no-store")])
            return [body]

        etag = f'"{hashlib.sha256(body).hexdigest()[:32]}"'
        headers += [("Cache-Control", CACHE_CONTROL), ("ETag", etag)]
        if _matches(if_none_match, etag):
            start_response("304 Not Modified", _without(headers, {"content-type", "content-length"}))
            return [b""]
        start_response(status, headers)
        return [body]

    return middleware

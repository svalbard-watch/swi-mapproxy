"""Browsers must revalidate the sea ice and avalanche tiles, and only those."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cache_headers import browser_cache_headers  # noqa: E402

TILE = "/wmts/met_icechart/webmercator/5/17/4.png"
# What MapProxy sends for a Redis-cached tile: the same ETag whatever the image
MAPPROXY_HEADERS = [
    ("Content-type", "image/png"),
    ("ETag", "c7485dcc8d256a6f197ed7802687f252"),
    ("Cache-control", "public, max-age=259200, s-maxage=259200"),
    ("Access-control-allow-origin", "*"),
]


class Body(list):
    closed = False

    def close(self):
        self.closed = True


class FakeMapProxy:
    def __init__(self, image=b"ice v1", status="200 OK", headers=MAPPROXY_HEADERS):
        self.image, self.status, self.headers = image, status, headers
        self.environ = None

    def __call__(self, environ, start_response):
        self.environ = environ
        start_response(self.status, list(self.headers))
        self.body = Body([self.image])
        return self.body


def get(app, path=TILE, **environ):
    response = {}

    def start_response(status, headers, exc_info=None):
        response["status"] = status
        response["headers"] = {name.lower(): value for name, value in headers}

    response["body"] = b"".join(
        browser_cache_headers(app)({"PATH_INFO": path, **environ}, start_response)
    )
    return response


class VolatileTileTest(unittest.TestCase):
    def test_browser_must_revalidate(self):
        upstream = FakeMapProxy()
        response = get(upstream)
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(response["body"], b"ice v1")
        self.assertEqual(response["headers"]["cache-control"], "public, no-cache")
        self.assertEqual(response["headers"]["access-control-allow-origin"], "*")
        self.assertTrue(upstream.body.closed)

    def test_every_volatile_path(self):
        for path in (
            TILE,
            "/wmts/avalanche-forecast-0/webmercator/5/17/4.png",
            "/wmts/avalanche-forecast-1/webmercator/5/17/4.png",
            "/tiles/met_icechart/webmercator/5/17/4.png",
            "/tms/1.0.0/met_icechart/webmercator/5/17/4.png",
        ):
            with self.subTest(path=path):
                self.assertEqual(get(FakeMapProxy(), path)["headers"]["cache-control"], "public, no-cache")

    def test_etag_follows_the_image(self):
        first = get(FakeMapProxy(b"ice v1"))["headers"]["etag"]
        self.assertEqual(get(FakeMapProxy(b"ice v1"))["headers"]["etag"], first)
        self.assertNotEqual(get(FakeMapProxy(b"ice v2"))["headers"]["etag"], first)

    def test_unchanged_image_is_not_sent_again(self):
        etag = get(FakeMapProxy())["headers"]["etag"]
        for sent in (etag, f"W/{etag}", f'"other", {etag}'):
            with self.subTest(sent=sent):
                response = get(FakeMapProxy(), HTTP_IF_NONE_MATCH=sent)
                self.assertEqual(response["status"], "304 Not Modified")
                self.assertEqual(response["body"], b"")
                self.assertEqual(response["headers"]["etag"], etag)
                self.assertNotIn("content-type", response["headers"])

    def test_changed_image_is_sent(self):
        etag = get(FakeMapProxy(b"ice v1"))["headers"]["etag"]
        response = get(FakeMapProxy(b"ice v2"), HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(response["body"], b"ice v2")

    def test_validators_stored_before_this_change_are_ignored(self):
        upstream = FakeMapProxy()
        response = get(
            upstream,
            HTTP_IF_NONE_MATCH="c7485dcc8d256a6f197ed7802687f252",
            HTTP_IF_MODIFIED_SINCE="Sat, 12 Dec 2026 12:00:00 GMT",
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertNotIn("HTTP_IF_NONE_MATCH", upstream.environ)
        self.assertNotIn("HTTP_IF_MODIFIED_SINCE", upstream.environ)

    def test_errors_are_not_stored(self):
        response = get(FakeMapProxy(status="500 Internal Server Error"))
        self.assertEqual(response["status"], "500 Internal Server Error")
        self.assertEqual(response["headers"]["cache-control"], "no-store")
        self.assertNotIn("etag", response["headers"])

    def test_uncacheable_image_is_not_stored(self):
        response = get(FakeMapProxy(headers=[("Cache-Control", "no-cache, no-store")]))
        self.assertEqual(response["headers"], {"cache-control": "no-store"})


class OtherPathTest(unittest.TestCase):
    def test_passes_through_untouched(self):
        for path in (
            "/wmts/nve_slope_steepness/webmercator/5/17/4.png",
            "/wmts/1.0.0/WMTSCapabilities.xml",
            "/service",
        ):
            with self.subTest(path=path):
                upstream = FakeMapProxy()
                response = get(upstream, path, HTTP_IF_NONE_MATCH="x")
                self.assertEqual(
                    response["headers"],
                    {name.lower(): value for name, value in MAPPROXY_HEADERS},
                )
                self.assertEqual(upstream.environ["HTTP_IF_NONE_MATCH"], "x")


if __name__ == "__main__":
    unittest.main()

import json
import re
from xml.etree import ElementTree

from tests.test_holdings import _register

PUBLIC_URL = "https://daraiito.ir/"


def test_landing_signals_match_public_sitemap(client):
    response = client.get("/?utm_source=check", headers={"host": "portfolio.vahidtwo.ir"})
    assert response.status_code == 200 and "X-Robots-Tag" not in response.headers
    html = response.text
    assert html.count('rel="canonical"') == 1
    assert f'rel="canonical" href="{PUBLIC_URL}"' in html
    assert re.search(r'<meta name="google-site-verification" content="[A-Za-z0-9_-]+">', html)
    assert f'property="og:url" content="{PUBLIC_URL}"' in html
    assert "بودجهٔ ماهانه" in re.search(r'<meta name="description" content="([^"]+)"', html)[1]
    website = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html)[1])
    assert website["@type"] == "WebSite" and website["url"] == PUBLIC_URL and website["inLanguage"] == "fa"
    assert website["alternateName"] == ["داراییتو", "Daraiito", "Darayito"]

    robots = client.get("/robots.txt")
    assert robots.status_code == 200 and f"Sitemap: {PUBLIC_URL}sitemap.xml" in robots.text
    assert "Disallow:" not in robots.text
    assert client.head("/robots.txt").status_code == 200
    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200 and "xml" in sitemap.headers["content-type"]
    root = ElementTree.fromstring(sitemap.content)
    urls = [loc.text for loc in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    assert urls == [PUBLIC_URL, PUBLIC_URL + "guides/personal-assets", PUBLIC_URL + "guides/monthly-expenses"]
    assert client.head("/sitemap.xml").status_code == 200


def test_public_guides_are_linked_and_indexable(client):
    homepage = client.get("/").text
    guides = {
        "/guides/personal-assets": ("مدیریت دارایی شخصی", "/assets", "۶۰٬۰۰۰٬۰۰۰"),
        "/guides/monthly-expenses": ("مدیریت خرج و مخارج", "/dashboard?tab=daily", "۱٬۸۰۰٬۰۰۰"),
    }
    for path, (topic, feature, result) in guides.items():
        assert f'href="{path}">راهنمای {topic}</a>' in homepage
        response = client.get(path + "?utm_source=check", headers={"host": "portfolio.vahidtwo.ir"})
        assert response.status_code == 200 and "X-Robots-Tag" not in response.headers
        html = response.text
        url = PUBLIC_URL.rstrip("/") + path
        assert html.count('rel="canonical"') == 1
        assert f'rel="canonical" href="{url}"' in html
        assert f'property="og:url" content="{url}"' in html
        assert f"<title>{topic} | دارایی‌تو</title>" in html
        assert f"<h1>{topic}</h1>" in html
        assert f'href="{feature}"' in html
        assert f'data-mask="portfolio">{result} تومان' in html
        assert 'rel="preload" as="image"' not in html
        assert client.head(path).status_code == 200
    missing = client.get("/guides/unknown")
    assert missing.status_code == 404 and missing.headers["X-Robots-Tag"] == "noindex"


def test_private_responses_keep_access_controls_and_send_noindex(client):
    for path in ("/dashboard", "/profile", "/assets", "/auth", "/api/spends"):
        response = client.get(path, follow_redirects=False)
        assert response.headers["X-Robots-Tag"] == "noindex", path
        if path not in ("/auth", "/api/spends"):
            assert response.status_code == 303
    _register(client)
    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200 and dashboard.headers["X-Robots-Tag"] == "noindex"


def test_responsive_preloads_match_landing_picture_and_assets_exist(client):
    html = client.get("/").text
    preloads = re.findall(r'rel="preload" as="image" imagesrcset="([^"]+)" imagesizes="([^"]+)"', html)
    pictures = re.findall(r'<(?:source|img) [^>]+?srcset="([^"]+)" sizes="([^"]+)"', html)
    assert len(preloads) == 2 and set(preloads) == set(pictures)
    for srcset, _ in preloads:
        entries = [item.strip().split() for item in srcset.split(",")]
        assert [width for _, width in entries] == ["560w", "780w", "1120w", "1680w"]
        sizes = [len(client.get(url).raise_for_status().content) for url, _ in entries]
        assert sizes[0] < sizes[1] < sizes[2] < sizes[3]

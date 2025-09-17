#!/usr/bin/env python3
"""
collect_pages.py

Collects all URLs from a site's sitemaps.

Features:
- Traverses sitemap.xml, sitemap_index.xml, and page-sitemap.xml.
- If toggle_post = True, includes post-sitemap.xml.
- If toggle_category = True, includes category-sitemap.xml.
- Parses sitemap indexes recursively.
"""

import requests
from xml.etree import ElementTree as ET
from urllib.parse import urljoin, urlparse

# ---------- Global toggles ----------
toggle_post = True
toggle_category = True

# ---------- Config ----------
USER_AGENT = "sitemap-collector/1.0 (+https://example.com)"
DEFAULT_TIMEOUT = 15


def fetch_xml(url):
    """Fetch and parse XML from a URL. Return ElementTree root or None."""
    try:
        headers = {"User-Agent": USER_AGENT}
        resp = requests.get(url, headers=headers, timeout=DEFAULT_TIMEOUT)
        resp.raise_for_status()
        return ET.fromstring(resp.content)
    except Exception as e:
        print(f"Failed to fetch {url}: {e}")
        return None


def parse_sitemap(root):
    """Parse a <urlset> sitemap and return list of URLs."""
    urls = []
    for url_tag in root.findall("{*}url"):
        loc = url_tag.find("{*}loc")
        if loc is not None and loc.text:
            urls.append(loc.text.strip())
    return urls


def parse_sitemap_index(root):
    """Parse a <sitemapindex> and return list of sitemap URLs."""
    sitemaps = []
    for sm_tag in root.findall("{*}sitemap"):
        loc = sm_tag.find("{*}loc")
        if loc is not None and loc.text:
            sitemaps.append(loc.text.strip())
    return sitemaps


def collect_sitemap(url, visited=None):
    """Recursively collect URLs from sitemap or sitemap index."""
    visited = visited or set()
    urls = []
    if url in visited:
        return urls
    visited.add(url)

    root = fetch_xml(url)
    if root is None:
        return urls

    tag = root.tag.lower()
    if "urlset" in tag:  # plain sitemap
        urls.extend(parse_sitemap(root))
    elif "sitemapindex" in tag:  # sitemap index
        for sm_url in parse_sitemap_index(root):
            urls.extend(collect_sitemap(sm_url, visited))
    return urls


def collect_site_pages(base_url):
    """Collect all pages for a site based on known sitemap locations."""
    collected = []
    base = base_url.rstrip("/")

    candidates = [
        "/sitemap.xml",
        "/sitemap_index.xml",
        "/page-sitemap.xml",
    ]
    if toggle_post:
        candidates.append("/post-sitemap.xml")
    if toggle_category:
        candidates.append("/category-sitemap.xml")

    for path in candidates:
        sitemap_url = urljoin(base + "/", path.lstrip("/"))
        urls = collect_sitemap(sitemap_url)
        if urls:
            print(f"Collected {len(urls)} URLs from {sitemap_url}")
        collected.extend(urls)

    # deduplicate
    collected = list(dict.fromkeys(collected))
    return collected


if __name__ == "__main__":
    # Example usage
    site = "google.com"
    pages = collect_site_pages(site)
    print(f"\nTotal pages collected: {len(pages)}")
    for p in pages:
        print(p)

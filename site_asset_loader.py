#!/usr/bin/env python3
"""
scrape_assets.py

Todo Usage:
    python site_asset_loader.py https://example.com --download --outdir assets

What it does:
 - Fetches HTML for the given URL.
 - Parses the HTML and finds images, scripts, stylesheets, video/poster, source tags, and a few common lazy-src attributes.
 - Resolves relative URLs against the page base.
 - Optionally downloads found assets concurrently into an output directory.
 - Checks robots.txt by default (skip with --ignore-robots).
"""

import argparse
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from requests.exceptions import RequestException
from urllib import robotparser

# ---------- Config ----------
DEFAULT_TIMEOUT = 15  # seconds for HTTP requests
MAX_WORKERS = 10  # concurrent downloads
USER_AGENT = "asset-scraper/1.0 (+https://example.com)"


# ---------- Helpers ----------
def fetch_html(url, timeout=DEFAULT_TIMEOUT, headers=None):
    headers = headers or {"User-Agent": USER_AGENT}
    resp = requests.get(url, timeout=timeout, headers=headers)
    resp.raise_for_status()
    return resp.text, resp.url  # return final URL after redirects


def is_valid_asset_url(url):
    if not url:
        return False
    parsed = urlparse(url)
    # only http(s) schemes or protocol-relative (handled elsewhere)
    return parsed.scheme in ("http", "https")


def normalize_url(url, base):
    """
    Resolve relative urls and handle protocol-relative URLs (//example.com/path).
    """
    if not url:
        return None
    url = url.strip()
    # ignore javascript: and mailto:
    if url.startswith("javascript:") or url.startswith("mailto:"):
        return None
    # handle protocol-relative
    if url.startswith("//"):
        base_scheme = urlparse(base).scheme or "http"
        return f"{base_scheme}:{url}"
    return urljoin(base, url)


def find_assets(soup, base_url):
    """
    Returns a dict mapping asset-type -> set(urls).
    Types: images, scripts, stylesheets, videos, sources, others
    """
    assets = {
        "images": set(),
        "scripts": set(),
        "stylesheets": set(),
        "videos": set(),
        "sources": set(),
        "others": set(),
    }

    # images: <img src>, <img srcset>, <picture> <source srcset>, common lazy attributes
    for img in soup.find_all("img"):
        for attr in ("src", "data-src", "data-lazy", "data-original"):
            val = img.get(attr)
            if val:
                # srcset may contain multiple urls: "a.jpg 1x, b.jpg 2x"
                if attr == "src" and "," in val and " " in val:
                    # parse srcset
                    parts = [p.strip().split(" ")[0] for p in val.split(",")]
                    for p in parts:
                        nurl = normalize_url(p, base_url)
                        if nurl:
                            assets["images"].add(nurl)
                else:
                    nurl = normalize_url(val, base_url)
                    if nurl:
                        assets["images"].add(nurl)
        # srcset attribute
        if img.get("srcset"):
            srcset = img.get("srcset")
            parts = [p.strip().split(" ")[0] for p in srcset.split(",") if p.strip()]
            for p in parts:
                nurl = normalize_url(p, base_url)
                if nurl:
                    assets["images"].add(nurl)

    # <picture> and <source> tags (for responsive images and video sources)
    for source in soup.find_all("source"):
        for attr in ("src", "srcset", "data-src", "data-srcset"):
            val = source.get(attr)
            if val:
                if attr.endswith("srcset"):
                    parts = [p.strip().split(" ")[0] for p in val.split(",")]
                    for p in parts:
                        nurl = normalize_url(p, base_url)
                        if nurl:
                            assets["sources"].add(nurl)
                else:
                    nurl = normalize_url(val, base_url)
                    if nurl:
                        assets["sources"].add(nurl)

    # scripts
    for s in soup.find_all("script"):
        val = s.get("src")
        if val:
            nurl = normalize_url(val, base_url)
            if nurl:
                assets["scripts"].add(nurl)

    # stylesheets: <link rel="stylesheet" href="...">
    for link in soup.find_all("link", href=True):
        rel = (link.get("rel") or [])
        href = link.get("href")
        if href:
            nurl = normalize_url(href, base_url)
            if not nurl:
                continue
            # common stylesheet rel values
            if "stylesheet" in " ".join(rel).lower() or link.get("type") == "text/css":
                assets["stylesheets"].add(nurl)
            else:
                # could still be an icon or preload
                assets["others"].add(nurl)

    # video tags (poster attribute) and source inside video
    for vid in soup.find_all("video"):
        poster = vid.get("poster")
        if poster:
            nurl = normalize_url(poster, base_url)
            if nurl:
                assets["videos"].add(nurl)
        for source in vid.find_all("source"):
            src = source.get("src")
            if src:
                nurl = normalize_url(src, base_url)
                if nurl:
                    assets["videos"].add(nurl)

    # meta tags (og:image, twitter:image)
    for meta in soup.find_all("meta"):
        name = (meta.get("property") or meta.get("name") or "").lower()
        if name in ("og:image", "og:image:url", "twitter:image"):
            val = meta.get("content")
            if val:
                nurl = normalize_url(val, base_url)
                if nurl:
                    assets["images"].add(nurl)

    # inline CSS url(...) references in style tags and style attributes
    url_regex = re.compile(r"url\(['\"]?(.*?)['\"]?\)")
    for style in soup.find_all("style"):
        text = style.string or ""
        for m in url_regex.findall(text):
            nurl = normalize_url(m, base_url)
            if nurl:
                assets["others"].add(nurl)

    # style attributes on elements
    for tag in soup.find_all(attrs={"style": True}):
        style_text = tag.get("style", "")
        for m in url_regex.findall(style_text):
            nurl = normalize_url(m, base_url)
            if nurl:
                assets["others"].add(nurl)

    # favicons and manifest files
    for link in soup.find_all("link", href=True):
        href = link.get("href")
        if href:
            nurl = normalize_url(href, base_url)
            if nurl:
                rels = " ".join(link.get("rel") or [])
                if "icon" in rels or "manifest" in rels:
                    assets["others"].add(nurl)

    # remove invalid or duplicate URLs and ensure schemes
    for k in list(assets.keys()):
        cleaned = set()
        for u in assets[k]:
            if is_valid_asset_url(u):
                cleaned.add(u)
        assets[k] = cleaned

    return assets


def check_robots_allowed(target_url, user_agent=USER_AGENT):
    """
    Check robots.txt for the domain. Return True if allowed, False if disallowed or unknown.
    """
    parsed = urlparse(target_url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = robotparser.RobotFileParser()
    try:
        rp.set_url(robots_url)
        rp.read()
        return rp.can_fetch(user_agent, target_url)
    except Exception:
        # if robots can't be read, return True to avoid blocking by default.
        return True


def download_asset(session, url, outdir, timeout=DEFAULT_TIMEOUT):
    """
    Download a single asset with the provided requests.Session.
    Returns tuple(url, local_path or None, error or None)
    """
    try:
        local_name = os.path.basename(urlparse(url).path) or "index"
        # if query string present, append a short safe hash
        qs = urlparse(url).query
        if qs:
            # sanitize
            import hashlib
            h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
            name, ext = os.path.splitext(local_name)
            local_name = f"{name}_{h}{ext or ''}"
        local_path = os.path.join(outdir, local_name)
        # avoid overwriting different files with same name; if exists, append numeric suffix
        base, ext = os.path.splitext(local_path)
        i = 1
        while os.path.exists(local_path):
            local_path = f"{base}_{i}{ext}"
            i += 1

        with session.get(url, stream=True, timeout=timeout, headers={"User-Agent": USER_AGENT}) as r:
            r.raise_for_status()
            with open(local_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
        return (url, local_path, None)
    except RequestException as e:
        return (url, None, str(e))
    except Exception as e:
        return (url, None, str(e))


# ---------- CLI / main ----------
def scrape_assets(
    url: str,
    download: bool = False,
    outdir: str = "assets",
    ignore_robots: bool = True,
    workers: int = MAX_WORKERS,
    ):
    # simple URL validity check
    if not urlparse(url).scheme:
        print("Adding http:// to URL (no scheme provided).")
        url = "http://" + url

    # robots.txt check
    if not ignore_robots:
        allowed = check_robots_allowed(url)
        if not allowed:
            print("robots.txt disallows fetching this URL for our user-agent. Set ignore_robots=True to override.")
            return

    # fetch HTML
    print(f"Fetching HTML from {url} ...")
    try:
        html, final_url = fetch_html(url)
    except RequestException as e:
        print("Failed to fetch page:", e)
        return

    print(f"Parsing HTML (base: {final_url}) ...")
    soup = BeautifulSoup(html, "html.parser")

    assets = find_assets(soup, final_url)

    # print summary
    total = sum(len(v) for v in assets.values())
    print(f"Found {total} assets:")
    for k, v in assets.items():
        print(f"  {k}: {len(v)}")

    for k, urls in assets.items():
        if not urls:
            continue
        print(f"\n--- {k} ---")
        for u in sorted(urls):
            print(u)

    # optionally download
    if download:
        os.makedirs(outdir, exist_ok=True)
        to_download = []
        for urls in assets.values():
            to_download.extend(list(urls))

        if not to_download:
            print("No assets to download.")
            return

        print(f"\nDownloading {len(to_download)} assets to '{outdir}' with {workers} workers...")
        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT})
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(download_asset, session, u, outdir): u for u in to_download}
            for fut in as_completed(futures):
                url_done = futures[fut]
                try:
                    u, path, err = fut.result()
                    if err:
                        print(f"[FAILED] {u} -> {err}")
                    else:
                        print(f"[OK] {u} -> {path}")
                except Exception as e:
                    print(f"[ERROR] {url_done} -> {e}")
        session.close()



if __name__ == "__main__":
    scrape_assets(
    url="https://google.com",
    download=True,
    outdir="downloads",
    ignore_robots=True,
    workers=5
    )

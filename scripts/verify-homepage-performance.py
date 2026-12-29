"""Validate homepage image variants and optionally compare content with a Git ref.

Run: python scripts/verify-homepage-performance.py --baseline-ref <commit>
Requires BeautifulSoup and Pillow.
"""

import argparse
from html.parser import HTMLParser
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

from PIL import Image
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parents[1]


class Homepage(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.images = []
        self.sources = []
        self.links = []
        self.text = []
        self.hidden = 0
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style"):
            self.hidden += 1
        if tag == "img":
            self.images.append(attrs)
        if tag == "source":
            self.sources.append(attrs)
        if tag == "a":
            self.links.append(attrs)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.text.extend(data.split())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-ref")
    args = parser.parse_args()
    source_html = (ROOT / "index.html").read_text(encoding="utf-8")
    page = Homepage(source_html)
    assert len(page.images) == len(page.sources) == 14
    small_bytes = large_bytes = original_bytes = 0
    for image, source in zip(page.images, page.sources):
        original = ROOT / urlsplit(image["src"]).path.lstrip("/")
        original_bytes += original.stat().st_size
        assert image.get("alt"), original.name
        assert int(image["width"]) > 0 and int(image["height"]) > 0
        assert source["type"] == "image/webp"
        variants = [part.strip().split() for part in source["srcset"].split(",")]
        assert len(variants) == 2
        for index, (path, descriptor) in enumerate(variants):
            asset = ROOT / urlsplit(path).path.lstrip("/")
            with Image.open(asset) as decoded:
                decoded.load()
                assert decoded.format == "WEBP"
                assert decoded.width == int(descriptor[:-1])
                expected_height = decoded.width * int(image["height"]) / int(image["width"])
                assert abs(decoded.height - expected_height) <= 0.51, asset.name
            if index == 0:
                small_bytes += asset.stat().st_size
            else:
                large_bytes += asset.stat().st_size
        if "profile-img" in image.get("class","").split():
            assert image.get("fetchpriority") == "high"
            assert image.get("loading") != "lazy"
        else:
            assert image.get("loading") == "lazy"
            assert image.get("decoding") == "async"
    with Image.open(ROOT / "assets/optimized/favicon-32.png") as favicon:
        assert favicon.size == (32, 32)
    for link in page.links:
        if link.get("download"):
            assert (ROOT / urlsplit(link["href"]).path.lstrip("/")).is_file()
    if args.baseline_ref:
        baseline_html = subprocess.check_output(
            ["git", "show", f"{args.baseline_ref}:index.html"], cwd=ROOT
        ).decode("utf-8")
        def outside_cards(html):
            soup = BeautifulSoup(html,"html.parser")
            for card in soup.select(".pub-item"):
                card.decompose()
            return Homepage(str(soup))
        rest, previous = outside_cards(source_html), outside_cards(baseline_html)
        assert rest.text == previous.text, "Visible homepage text changed outside publications"
        assert rest.links == previous.links, "Link attributes changed outside publications"
        assert rest.images == previous.images, "Image attributes changed outside publications"
        originals = [i["src"].lstrip("/") for i in Homepage(baseline_html).images]
        assert [i["src"].lstrip("/") for i in page.images if i["src"].lstrip("/") in originals] == originals
        print("PASS: text, links and images outside publications and all original image fallbacks unchanged")
    print(f"PASS: all {len(page.images)} responsive image pairs, dimensions, priority and local downloads")
    print(f"Full image set: original={original_bytes:,} B; small={small_bytes:,} B; retina={large_bytes:,} B")
    print(f"Image payload savings: small={1-small_bytes/original_bytes:.1%}; retina={1-large_bytes/original_bytes:.1%}")


if __name__ == "__main__":
    main()

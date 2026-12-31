"""Validate public review materials, resource parity and local website links."""

import struct
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

from fwbench_core.images import load_image
from fwbench_core.programming import PROGRAMMERS

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "website/public"


class Links(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.languages = set()
        self.page = page

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "section":
            self.languages.add(attrs.get("lang"))
        for k in ("href", "src"):
            url = attrs.get(k, "")
            if url and not url.startswith(("https://", "#", "mailto:")):
                path = (self.page.parent / url).resolve()
                if path.is_dir():
                    path /= "index.html"
                assert path.is_relative_to(PUBLIC) and path.is_file(), path


def strings(directory, source="main"):
    xml = ROOT / "android/src" / source / "res" / directory / "strings.xml"
    return {item.get("name"): item.text for item in ElementTree.parse(xml).getroot()}


def main():
    en, es = strings("values"), strings("values-es")
    assert en.keys() == es.keys()
    play = strings("values", "play")
    assert play.keys() == strings("values-es", "play").keys()
    assert "remove_ads" in play and not play.keys() & en.keys()
    assert es["review_upload"] == '"Revisar programación"'
    for slug in ("", "support", "licenses", "privacy", "downloads"):
        index = PUBLIC / slug / "index.html"
        links = Links(index)
        links.feed(index.read_text())
        assert links.languages == {"en", "es"}
    sample = PUBLIC / "downloads/review.fwpack"
    image = load_image(sample.name, sample.read_bytes())
    assert image.metadata["protocol"] not in PROGRAMMERS
    assert image.sha256.startswith("c00e27000565")
    for name, size in [("icon", (512, 512)), ("feature", (1024, 500))]:
        data = (ROOT / f"distribution/google-play/{name}.png").read_bytes()
        assert struct.unpack(">II", data[16:24]) == size


if __name__ == "__main__":
    main()

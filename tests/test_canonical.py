from html.parser import HTMLParser
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
CANONICAL_URL = 'https://sakimyto.com/lab/odekake'


class _HeadAndLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_head = False
        self.canonicals: list[str | None] = []
        self.og_urls: list[str | None] = []
        self.anchor_hrefs: list[str | None] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): v for k, v in attrs}
        if tag == 'head':
            self.in_head = True
        elif self.in_head and tag == 'link':
            rel_tokens = (attr_map.get('rel') or '').lower().split()
            if 'canonical' in rel_tokens:
                self.canonicals.append(attr_map.get('href'))
        elif self.in_head and tag == 'meta':
            if (attr_map.get('property') or '').lower() == 'og:url':
                self.og_urls.append(attr_map.get('content'))
        elif tag == 'a':
            self.anchor_hrefs.append(attr_map.get('href'))

    def handle_endtag(self, tag: str) -> None:
        if tag == 'head':
            self.in_head = False


def assert_canonical_odekake(html_text: str) -> None:
    """Assert that canonical, og:url, and back-link all point cleanly to sakimyto.com/lab/odekake."""
    parser = _HeadAndLinkParser()
    parser.feed(html_text)
    parser.close()

    assert parser.canonicals == [CANONICAL_URL], (
        f'expected exact single canonical={CANONICAL_URL!r}, got {parser.canonicals!r}'
    )
    assert parser.og_urls == [CANONICAL_URL], (
        f'expected exact single og:url={CANONICAL_URL!r}, got {parser.og_urls!r}'
    )
    assert CANONICAL_URL in parser.anchor_hrefs, (
        f'expected visible anchor href={CANONICAL_URL!r}, got {parser.anchor_hrefs!r}'
    )


class CanonicalTests(unittest.TestCase):
    def test_template_and_built_index_declare_canonical_odekake(self) -> None:
        for rel_path in ('tpl.html', 'index.html'):
            with self.subTest(file=rel_path):
                assert_canonical_odekake((ROOT / rel_path).read_text(encoding='utf-8'))

    def test_rejects_broken_canonical_variants(self) -> None:
        template = (ROOT / 'tpl.html').read_text(encoding='utf-8')
        canonical_tag = f'<link rel="canonical" href="{CANONICAL_URL}">'
        og_url_tag = f'<meta property="og:url" content="{CANONICAL_URL}">'
        variants = [
            ('missing_canonical', template.replace(canonical_tag, ''), 'canonical='),
            (
                'duplicate_canonical',
                template.replace(canonical_tag, f'{canonical_tag}\n{canonical_tag}'),
                'canonical=',
            ),
            (
                'self_github_io_canonical',
                template.replace(
                    canonical_tag,
                    '<link rel="canonical" href="https://sakimyto.github.io/tokyo-date-spots/">',
                ),
                'canonical=',
            ),
            ('missing_og_url', template.replace(og_url_tag, ''), 'og:url='),
            (
                'duplicate_og_url',
                template.replace(og_url_tag, f'{og_url_tag}\n{og_url_tag}'),
                'og:url=',
            ),
            (
                'missing_visible_link',
                template.replace(f'<a href="{CANONICAL_URL}">', '<a href="https://example.invalid/">'),
                'visible anchor href=',
            ),
        ]
        for label, broken_html, expected_msg in variants:
            with self.subTest(variant=label), self.assertRaisesRegex(AssertionError, expected_msg):
                assert_canonical_odekake(broken_html)


if __name__ == '__main__':
    unittest.main()

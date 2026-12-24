import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


STYLE = re.compile(
    r'<link rel="stylesheet" href="\.\./assets/([\w.-]+\.css)">'
    r'|<style data-asset="([\w.-]+\.css)">.*?</style>',
    re.S,
)
SCRIPT = re.compile(
    r'<script src="\.\./assets/([\w.-]+\.js)"></script>'
    r'|<script data-asset="([\w.-]+\.js)">.*?</script>',
    re.S,
)
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.S)
CSS_LINK = re.compile(
    r"""url\(\s*("[^"]*"|'[^']*'|[^"')]+)"""
    r"""|@import\s+("[^"]*"|'[^']*')""",
    re.I,
)


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids = set()
        self.links = []
        self.css = []
        self.in_style = False
        self.feed(text)
        self.close()
        for match in CSS_LINK.finditer(CSS_COMMENT.sub("", "".join(self.css))):
            link = (match[1] or match[2]).strip().strip("\"'")
            if link and not link.startswith("#"):
                self.links.append(link)

    def handle_starttag(self, tag, attrs):
        self.in_style = tag == "style"
        for name, value in attrs:
            if name == "id":
                self.ids.add(value)
            elif name in ("href", "src") and value:
                self.links.append(value)
            elif name == "style" and value:
                self.css.append(value + "\n")

    def handle_endtag(self, tag):
        self.in_style = False

    def handle_data(self, data):
        if self.in_style:
            self.css.append(data)


def inline(text, assets):
    def style(match):
        name = match[1] or match[2]
        css = (assets / name).read_text(encoding="utf-8").strip()
        return f'<style data-asset="{name}">\n{css}\n</style>'

    def script(match):
        name = match[1] or match[2]
        js = (assets / name).read_text(encoding="utf-8").strip()
        js = js.replace("</script", "<\\/script")
        return f'<script data-asset="{name}">\n{js}\n</script>'

    return SCRIPT.sub(script, STYLE.sub(style, text))


def find_problems(lessons, pages):
    problems = []
    for path, page in pages.items():
        for link in page.links:
            url = urlsplit(link)
            if url.scheme == "file":
                problems.append(f"{path.name}: {link} is a file:// link")
                continue
            if url.scheme or url.netloc:
                continue
            target = (lessons / unquote(url.path)).resolve() if url.path else path
            if not target.is_relative_to(lessons):
                problems.append(f"{path.name}: {link} is outside lessons/")
            elif not target.is_file():
                problems.append(f"{path.name}: {link} does not exist")
            elif url.fragment and target in pages:
                if unquote(url.fragment) not in pages[target].ids:
                    problems.append(f"{path.name}: {link} has no matching id")
    return problems


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: build.py <workspace>")
    workspace = Path(sys.argv[1]).resolve()
    lessons = workspace / "lessons"
    pages = {}
    for path in sorted(lessons.glob("*.html")):
        before = path.read_text(encoding="utf-8")
        try:
            after = inline(before, workspace / "assets")
        except FileNotFoundError as error:
            raise SystemExit(f"{path.name}: {error.filename} does not exist")
        if after != before:
            path.write_text(after, encoding="utf-8")
        pages[path] = Page(after)
    if not pages:
        raise SystemExit(f"no pages in {lessons}")
    problems = find_problems(lessons, pages)
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"built {len(pages)} pages, no problems")


if __name__ == "__main__":
    main()

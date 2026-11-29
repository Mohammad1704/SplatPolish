"""Check that every help link in the app and in the docs points at an existing heading.

Run: .venv\\Scripts\\python.exe app\\check_docs.py
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from PySide6.QtGui import QGuiApplication  # noqa: E402

from core import DOCS  # noqa: E402
from schema import FIELD_HELP, SETTINGS, slug  # noqa: E402
from ui import HELP_PAGES, doc_anchors  # noqa: E402

app = QGuiApplication(sys.argv[:1])
anchors = {p: doc_anchors(p) for p, _ in HELP_PAGES}
targets = []
for s in SETTINGS:
    targets.append((f"setting {s.key}", "todo#" + slug(s.label) if s.todo else s.help))
for key, (label, page, _) in FIELD_HELP.items():
    targets.append((f"field {key}", f"{page}#{slug(label)}"))
for extra in ("areas#drawing-tools", "areas#level", "areas#donor-on-top", "areas#walking-path", "areas#height-range",
              "align#fine-fit-match-distances"):
    targets.append(("app link", extra))
for p, _ in HELP_PAGES:
    for m in re.finditer(r"\]\(([a-z]+)\.md(?:#([a-z0-9-]+))?\)", (DOCS / f"{p}.md").read_text(encoding="utf-8")):
        targets.append((f"docs/{p}.md link", f"{m.group(1)}#{m.group(2) or ''}"))
bad = []
for where, t in targets:
    page, _, anchor = t.partition("#")
    if page not in anchors or (anchor and anchor not in anchors[page]):
        bad.append(f"{where}: {t}")
print(f"{len(targets)} help links checked, {len(bad)} broken")
for b in bad:
    print("  BROKEN", b)
sys.exit(1 if bad else 0)

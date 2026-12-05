"""The Home dashboard (what is done, what to do next, set-up health) and step 9, Result (the final splat)."""
import html
import os
import re
import shutil
from pathlib import Path

from PySide6.QtCore import QFile, QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
                               QProgressBar, QPushButton, QRadioButton, QSizePolicy, QVBoxLayout, QWidget)

import core
import splatmend
from pages import Page, clear, pill, show_in_folder
from ui import STATE_COLOURS, Banner, Card, icon, label

STEP_TITLES = {k: t for k, t, _ in core.STEPS}


def human_size(n):
    return f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


def number_badge(text, colour):
    w = QLabel(text)
    w.setFixedSize(28, 28)
    w.setAlignment(Qt.AlignmentFlag.AlignCenter)
    w.setStyleSheet(f"background: {colour}; color: #ffffff; border-radius: 14px; font-weight: 700;")
    return w


def flat(text, slot, ic=None, tip=""):
    b = QPushButton((" " if ic else "") + text)
    b.setObjectName("flat")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if ic:
        b.setIcon(icon(ic, "#2563eb", 13))
    if tip:
        b.setToolTip(tip)
    b.clicked.connect(slot)
    return b


# ---- Home --------------------------------------------------------------------------------------

class StageCard(QFrame):
    """One stage of the work: number, title, state, a short summary and the way in."""

    def __init__(self, num, title, sub, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.badge = number_badge(num, "#94a3b8")
        top.addWidget(self.badge)
        t = label(title, "cardTitle", wrap=True)
        top.addWidget(t, 1)
        lay.addLayout(top)
        lay.addWidget(label(sub, "muted", wrap=True))
        self.pill_box = QHBoxLayout()
        lay.addLayout(self.pill_box)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        lay.addWidget(self.bar)
        self.detail = label("", "small", wrap=True)
        self.detail.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.detail)
        lay.addStretch(1)
        self.button = QPushButton()
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)

    def set_state(self, text, state, detail="", progress=None):
        clear(self.pill_box)
        self.pill_box.addWidget(pill(text, state))
        self.pill_box.addStretch(1)
        self.badge.setStyleSheet(f"background: {STATE_COLOURS.get(state, '#94a3b8')}; color: #ffffff; "
                                 "border-radius: 14px; font-weight: 700;")
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))
        if progress is None:
            self.bar.hide()
        else:
            self.bar.setRange(0, progress[1])
            self.bar.setValue(progress[0])
            self.bar.show()


class HomePage(Page):
    def __init__(self, win):
        super().__init__(win, "home", "Welcome", "Patch a 3D scan with better areas from another scan, then repair "
                         "what is still missing with AI. Each project keeps every step and result together.", "index")
        self.learn.setText(" Getting started")

        # the next step
        self.next = QFrame()
        self.next.setObjectName("card")
        self.next.setStyleSheet("QFrame#card { border-left: 5px solid #2563eb; }")
        nl = QHBoxLayout(self.next)
        nl.setContentsMargins(18, 14, 18, 14)
        nl.setSpacing(16)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(label("NEXT STEP", "small"))
        self.next_head = label("", "cardTitle", wrap=True)
        self.next_head.setStyleSheet("font-size: 13pt;")
        col.addWidget(self.next_head)
        self.next_text = label("", "muted", wrap=True)
        col.addWidget(self.next_text)
        nl.addLayout(col, 1)
        self.next_alt = QPushButton()
        self.next_alt.setObjectName("flat")
        self.next_alt.setCursor(Qt.CursorShape.PointingHandCursor)
        nl.addWidget(self.next_alt, 0, Qt.AlignmentFlag.AlignVCenter)
        self.next_btn = QPushButton()
        self.next_btn.setObjectName("primary")
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        nl.addWidget(self.next_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.next_target, self.alt_target = "maps", "enhance"
        self.next_btn.clicked.connect(lambda: self.win.go(self.next_target))
        self.next_alt.clicked.connect(lambda: self.win.go(self.alt_target))
        self.body.addWidget(self.next)

        # the three stages
        self.body.addWidget(label("YOUR WORKFLOW", "small"))
        grid = QGridLayout()
        grid.setSpacing(12)
        self.stage_patch = StageCard("1", "Patch from another scan",
                                     "Line a second scan up with yours and swap in its better areas.")
        self.stage_enh = StageCard("2", "Enhance with AI · optional",
                                   "Fill holes and damaged areas that neither scan covers well.")
        self.stage_res = StageCard("3", "Result", "Choose the final splat and save a copy where you need it.")
        for i, c in enumerate((self.stage_patch, self.stage_enh, self.stage_res)):
            grid.addWidget(c, 0, i)
            grid.setColumnStretch(i, 1)
        self.stage_patch.button.clicked.connect(self.open_patch)
        self.stage_enh.button.clicked.connect(lambda: self.win.go("enhance"))
        self.stage_res.button.clicked.connect(lambda: self.win.go("result"))
        self.body.addLayout(grid)

        # projects and set-up
        row = QHBoxLayout()
        row.setSpacing(12)
        self.recent = Card("Projects")
        acts = QHBoxLayout()
        nb = QPushButton(" New project")
        nb.setIcon(icon("new", "#334155", 13))
        nb.clicked.connect(self.win.new_project)
        acts.addWidget(nb)
        ob = QPushButton(" Open…")
        ob.setIcon(icon("folder", "#334155", 13))
        ob.clicked.connect(self.win.open_dialog)
        acts.addWidget(ob)
        acts.addStretch(1)
        self.recent.add(acts)
        self.recent_list = QVBoxLayout()
        self.recent_list.setSpacing(2)
        self.recent.add(self.recent_list)
        self.recent.lay.addStretch(1)            # keep the list at the top when the card is taller
        row.addWidget(self.recent, 1)
        self.setup = Card("Set-up check")
        self.setup.head.addWidget(flat("Preferences…", self.win.open_prefs, "gear"))
        self.setup_list = QVBoxLayout()
        self.setup_list.setSpacing(5)
        self.setup.add(self.setup_list)
        self.setup.lay.addStretch(1)
        row.addWidget(self.setup, 1)
        self.body.addLayout(row)

    def open_patch(self):
        st = {k: core.status(self.prj, k).state for k in core.PATCH_STEPS}
        nxt = next((k for k in core.PATCH_STEPS if st[k] not in ("done", "skipped", "blocked")), None)
        self.win.go(nxt or "maps")

    def refresh(self):
        p, win = self.prj, self.win
        self.h1.setText(p.name if p.folder else "Welcome to ScanMerge Studio")
        # next step
        step, head, text = core.next_step(p)
        self.next_head.setText(head)
        self.next_text.setText(text)
        self.next_btn.setText(f"Go to {STEP_TITLES.get(step, step)} →")
        self.next_target = step
        alt = None
        if step == "maps" and p.folder and core.inspect_splat(p.map("base")["splat"])["ok"]:
            alt = ("Skip patching: repair with AI", "enhance")
        elif step == "enhance":
            alt = ("Go to Result", "result")
        self.next_alt.setVisible(alt is not None)
        if alt:
            self.next_alt.setText(alt[0])
            self.alt_target = alt[1]

        # stage 1
        done, total = core.stage_progress(p)
        chips = []
        for k in core.PATCH_STEPS:
            s = core.status(p, k)
            mark = {"done": "✓", "skipped": "–", "failed": "✕", "outdated": "!"}.get(s.state, "○")
            col = STATE_COLOURS.get(s.state, "#94a3b8") if s.state != "ready" else "#94a3b8"
            chips.append(f"<span style='color:{col}'>{mark}</span>&nbsp;{STEP_TITLES[k]}")
        if done == total:
            self.stage_patch.set_state("Done", "done", " &nbsp; ".join(chips), (done, total))
        elif done == 0:
            self.stage_patch.set_state("Not started", "ready", " &nbsp; ".join(chips), (done, total))
        else:
            self.stage_patch.set_state(f"{done} of {total} steps done", "running", " &nbsp; ".join(chips), (done, total))
        self.stage_patch.button.setText("Open" if done == 0 else "Continue")

        # stage 2
        st = core.status(p, "enhance")
        svc = win.studio
        probs = splatmend.blocking(svc.checks())
        vs = p.versions()
        if probs:
            self.stage_enh.set_state("Needs set-up", "outdated", html.escape(probs[0]["label"] + ": " + probs[0]["text"]))
        elif st.state == "done":
            last = vs[-1]
            self.stage_enh.set_state(st.text, "done", f"Newest: <b>{html.escape(last['file'])}</b> "
                                                      f"({html.escape(last.get('made', ''))})")
        elif st.state == "blocked":
            self.stage_enh.set_state("Waiting", "blocked", html.escape(st.detail))
        else:
            item = p.enhance_input()
            self.stage_enh.set_state("Optional", "ready",
                                     f"Would start from <b>{html.escape(Path(item[2]).name)}</b>." if item else "")
        running = win.pages["enhance"].sidebar_text() if "enhance" in win.pages else (False, "")
        if running[0]:
            self.stage_enh.set_state(running[1], "running")
        self.stage_enh.button.setText("Open the repair studio")

        # stage 3
        f = p.final()
        if f is None:
            self.stage_res.set_state("Nothing yet", "blocked", "The merged or repaired splat appears here.")
        else:
            info = core.inspect_splat(str(f))
            self.stage_res.set_state("Ready", "done", f"<b>{html.escape(f.name)}</b> · {html.escape(p.final_label())}"
                                                      + (f"<br/>{info['count']:,} splats" if info.get("count") else ""))
        self.stage_res.button.setText("See the result")

        # recent projects
        clear(self.recent_list)
        rec = [r for r in win.prefs.recent() if Path(r).is_file()][:6]
        if not rec:
            self.recent_list.addWidget(label("No projects yet. Start one with New project.", "muted"))
        for r in rec:
            d = core.load_json(r) or {}
            name = d.get("name") or Path(r).parent.name
            current = p.file is not None and win.prefs._same(r, p.file)
            b = QPushButton(("● " if current else "") + name)
            b.setObjectName("flat")
            b.setStyleSheet("text-align: left; font-weight: 600;" if current else "text-align: left;")
            b.setToolTip(str(Path(r).parent))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, rr=r: win.open_project(rr))
            line = QHBoxLayout()
            line.addWidget(b)
            line.addWidget(label(str(Path(r).parent), "small"), 1)
            self.recent_list.addLayout(line)

        # set-up
        clear(self.setup_list)
        items = [("Processing Python", "ok" if Path(win.prefs.python).is_file() else "error",
                  "Found." if Path(win.prefs.python).is_file() else "Not found. Set it in Preferences."),
                 ("GPU launcher", "ok" if Path(win.prefs.cuda).is_file() else "warn",
                  "Found." if Path(win.prefs.cuda).is_file() else "Not found: Polish, Compare and the 3D view need it.")]
        items += [(c["label"], c["state"], c["text"] if c["state"] != "ok" or c["key"] != "folder" else "Found.")
                  for c in svc.checks()]
        for name, state, text in items:
            col = {"ok": "#15803d", "warn": "#b45309", "error": "#b91c1c"}[state]
            mark = {"ok": "✓", "warn": "!", "error": "✕"}[state]
            w = QLabel(f"<span style='color:{col}'><b>{mark}</b></span>&nbsp; <b>{html.escape(name)}</b>"
                       f"<span style='color:#5f6b7a'> · {html.escape(text)}</span>")
            w.setTextFormat(Qt.TextFormat.RichText)
            w.setWordWrap(True)
            self.setup_list.addWidget(w)


# ---- 9 Result ----------------------------------------------------------------------------------

class SaveCopyThread(QThread):
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, src, dst, parent=None):
        super().__init__(parent)
        self.src, self.dst = src, dst

    def run(self):
        part = self.dst + ".part"
        try:
            shutil.copyfile(self.src, part)
            os.replace(part, self.dst)
            self.finished_ok.emit(self.dst)
        except OSError as e:
            try:
                os.remove(part)
            except OSError:
                pass
            self.failed.emit(str(e))


class ResultPage(Page):
    def __init__(self, win):
        super().__init__(win, "result", "The final result",
                         "One splat that combines everything you did. Choose which version is final, then save a copy "
                         "wherever you need it. Every version stays in the project folder.", "result")
        self.copier = None
        self.banner = Banner()
        self.last_copy = None
        self.banner.text.linkActivated.connect(lambda h: h == "copy" and self.last_copy and show_in_folder(self.last_copy))
        self.body.addWidget(self.banner)
        self.final_card = Card("Final splat")
        self.final_text = label("", wrap=True)
        self.final_text.setTextFormat(Qt.TextFormat.RichText)
        self.final_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.final_card.add(self.final_text)
        self.stale = label("", wrap=True)
        self.stale.setTextFormat(Qt.TextFormat.RichText)
        self.stale.setStyleSheet("color: #b45309;")
        self.stale.linkActivated.connect(lambda h: self.win.go(h))
        self.final_card.add(self.stale)
        acts = QHBoxLayout()
        self.save_btn = QPushButton(" Save a copy…")
        self.save_btn.setObjectName("primary")
        self.save_btn.setIcon(icon("save", "#ffffff", 13))
        self.save_btn.clicked.connect(self.save_copy)
        acts.addWidget(self.save_btn)
        self.show_btn = QPushButton(" Show in folder")
        self.show_btn.setIcon(icon("folder", "#334155", 13))
        self.show_btn.clicked.connect(lambda: self.prj.final() and show_in_folder(self.prj.final()))
        acts.addWidget(self.show_btn)
        self.view_btn = QPushButton(" Look in 3D")
        self.view_btn.setIcon(icon("view", "#334155", 13))
        self.view_btn.setToolTip("Open the 3D view with the final splat on the left and the base on the right")
        self.view_btn.clicked.connect(lambda: (self.win.go("view3d"), self.win.pages["view3d"].show_final()))
        acts.addWidget(self.view_btn)
        self.enh_btn = QPushButton(" Repair this one with AI")
        self.enh_btn.setIcon(icon("forward", "#334155", 13))
        self.enh_btn.clicked.connect(self.enhance_final)
        acts.addWidget(self.enh_btn)
        acts.addStretch(1)
        self.final_card.add(acts)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.hide()
        self.final_card.add(self.bar)
        self.body.addWidget(self.final_card)

        self.list_card = Card("All versions", "Pick the one to use as the final result. "
                                              "Automatic always uses the newest.")
        self.group = QButtonGroup(self)
        self.group.idClicked.connect(self.choose)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        self.list_card.add(self.rows)
        self.body.addWidget(self.list_card)
        self.nav(back=("enhance", "AI repair"), nxt=("view3d", "3D view"))
        self.choices = []

    def refresh(self):
        p = self.prj
        f = p.final()
        has = f is not None
        for b in (self.save_btn, self.show_btn, self.view_btn, self.enh_btn):
            b.setEnabled(has and self.copier is None)
        if has:
            info = core.inspect_splat(str(f))
            self.final_text.setText(
                f"<span style='font-size:13pt; font-weight:600'>{html.escape(f.name)}</span><br/>"
                f"{html.escape(p.final_label())} · {info['count']:,} splats · {human_size(f.stat().st_size)}<br/>"
                f"<span style='color:#5f6b7a'>{html.escape(str(f))}</span>")
        else:
            self.final_text.setText("<b>Nothing to show yet.</b> Run <b>Patch</b> (step 5), or save a repaired "
                                    "version in <b>AI repair</b> (step 8). The result appears here.")
        stale = ""
        if has and f == p.patch_result():
            for k, what in (("patch", "Patch"), ("polish", "Polish")):
                if core.status(p, k).state == "outdated" and f.parent == p.out(k)["dir"]:
                    stale = (f"<b>Out of date:</b> settings changed after this file was made. "
                             f"<a href='{k}'>Run {what} again</a> to update it.")
        self.stale.setText(stale)
        self.stale.setVisible(bool(stale))
        # versions
        clear(self.rows)
        for b in self.group.buttons():
            self.group.removeButton(b)
        self.choices = [("auto", "Automatic: the newest version", "", None)]
        pr = p.patch_result()
        if pr:
            kind = "Seam-polished patch" if pr == p.out("polish")["ply"] else "Merged patch"
            self.choices.append(("patch", f"{kind} · {pr.name}", "From the Patch stage", None))
        for v in p.versions():
            what = {"repair": "AI repair", "edit": "Edited in the studio", "download": "Saved from the studio",
                    "added": "Added"}.get(v.get("kind"), v.get("kind", ""))
            sub = " · ".join(x for x in (f"{what} of {v['from']}" if v.get("from") else what, v.get("note", ""),
                                         f"{v['count']:,} splats" if v.get("count") else "", v.get("made", "")) if x)
            self.choices.append((v["file"], v["file"], sub, v))
        want = p.enhance["final"]
        if want not in [c[0] for c in self.choices]:
            want = "auto"
        for i, (key, text, sub, v) in enumerate(self.choices):
            line = QHBoxLayout()
            rb = QRadioButton(text)
            rb.setChecked(key == want)
            self.group.addButton(rb, i)
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(rb)
            if sub:
                s = label(sub, "small", wrap=True)
                s.setContentsMargins(24, 0, 0, 4)
                col.addWidget(s)
            line.addLayout(col, 1)
            if v is not None:
                line.addWidget(flat("Show", lambda _=False, vv=v: show_in_folder(p.version_path(vv)), "folder"))
                line.addWidget(flat("Move to Recycle Bin", lambda _=False, vv=v: self.delete(vv), "delete",
                                    "Moves this version's file to the Recycle Bin and removes it from the list."))
            self.rows.addLayout(line)
        self.list_card.setVisible(len(self.choices) > 1)

    def choose(self, i):
        self.prj.enhance["final"] = self.choices[i][0]
        self.win.project_changed()

    def delete(self, v):
        path = self.prj.version_path(v)
        if QMessageBox.question(self, "Move to Recycle Bin",
                                f"Move {v['file']} to the Recycle Bin? You can restore it from there.") \
                != QMessageBox.StandardButton.Yes:
            return
        if path.is_file() and not QFile.moveToTrash(str(path)):
            QMessageBox.warning(self, "Move to Recycle Bin", f"Could not move {path} (is it open in another program?).")
            return
        e = self.prj.enhance
        e["versions"] = [x for x in e["versions"] if x is not v and x.get("file") != v["file"]]
        if e["final"] == v["file"]:
            e["final"] = "auto"
        self.win.project_changed()

    def enhance_final(self):
        f = self.prj.final()
        if f is None:
            return
        for key, _, path in self.prj.enhance_inputs():
            if Path(path) == f:
                self.prj.enhance["input"] = key
                break
        self.win.project_changed()
        enh = self.win.pages["enhance"]
        self.win.go("enhance")
        enh.load_input(self.prj.enhance_input())

    def save_copy(self):
        f = self.prj.final()
        if f is None or self.copier is not None:
            return
        safe = re.sub(r'[<>:"/\\|?*]+', "_", self.prj.name).strip() or "scan"
        start = str(Path(self.win.prefs.get("result/last_dir", str(Path.home() / "Desktop"))) / f"{safe}_final.ply")
        dst, _ = QFileDialog.getSaveFileName(self, "Save a copy of the final splat", start, "Gaussian splat (*.ply)")
        if not dst:
            return
        if Path(dst).resolve() == f.resolve():
            return
        self.win.prefs.set("result/last_dir", str(Path(dst).parent))
        self.bar.show()
        self.copier = SaveCopyThread(str(f), str(Path(dst)), self)
        self.copier.finished_ok.connect(self._copy_saved)
        self.copier.failed.connect(lambda e: self.banner.show_msg("bad", f"<b>Saving the copy failed.</b> {html.escape(e)}"))
        self.copier.finished.connect(self._copied)
        self.copier.start()
        self.refresh()

    def _copy_saved(self, dst):
        self.last_copy = dst                  # the link names no path: paths with '%' or '&' survive intact
        self.banner.show_msg("good", f"<b>Saved a copy</b> to {html.escape(dst)}. <a href='copy'>Show in folder</a>")

    def _copied(self):
        self.copier.deleteLater()
        self.copier = None
        self.bar.hide()
        self.refresh()

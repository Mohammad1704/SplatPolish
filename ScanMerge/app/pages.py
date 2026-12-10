"""The six step pages: Maps, Align, Colours, Areas, Patch, Compare."""
import copy
import html
import json
import math
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider,
                               QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

import core
from area_map import AREA_COLOURS, MapView, centroid, overlaps
from prealign import PrealignCard
from schema import settings_for, slug
from ui import (STATE_COLOURS, Banner, Card, Collapsible, Combo, DSpin, HelpButton, PathRow, SettingsBlock, StatTile,
                Switch, Thumb, dot_pixmap, field_help, field_tip, hline, icon, label, rgba, tip_html)


def clear(layout):
    while layout.count():
        it = layout.takeAt(0)
        if it.widget():
            w = it.widget()
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout():
            clear(it.layout())


def show_in_folder(path):
    p = Path(path)
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(p if p.is_dir() else p.parent)))


def pill(text, state):
    w = QLabel(text)
    col = STATE_COLOURS.get(state, "#94a3b8")
    w.setStyleSheet(f"background: {rgba(col, 30)}; color: {col}; border-radius: 10px; padding: 2px 10px; "
                    "font-weight: 600; font-size: 9pt;")
    w.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return w


class Page(QWidget):
    def __init__(self, win, step, title, lead, help_target, scroll=True):
        super().__init__()
        self.win, self.step = win, step
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(32, 20, 32, 10)
        hl.setSpacing(4)
        row = QHBoxLayout()
        self.h1 = label(title, "h1")
        row.addWidget(self.h1)
        row.addStretch(1)
        learn = QPushButton(" How this step works")
        learn.setObjectName("flat")
        learn.setIcon(icon("help", "#2563eb", 14))
        learn.setCursor(Qt.CursorShape.PointingHandCursor)
        learn.clicked.connect(lambda: win.help(help_target))
        row.addWidget(learn)
        hl.addLayout(row)
        self.learn = learn
        self.lead = label(lead, "lead", wrap=True)
        hl.addWidget(self.lead)
        outer.addWidget(head)
        if scroll:
            sa = QScrollArea()
            sa.setWidgetResizable(True)
            sa.setFrameShape(QFrame.Shape.NoFrame)
            body = QWidget()
            body.setObjectName("pageBody")
            wrap = QHBoxLayout(body)
            wrap.setContentsMargins(32, 6, 32, 28)
            col = QWidget()
            col.setObjectName("pageBody")
            col.setMaximumWidth(1000)
            col_lay = QVBoxLayout(col)
            col_lay.setContentsMargins(0, 0, 0, 0)
            self.body = QVBoxLayout()
            self.body.setSpacing(14)
            col_lay.addLayout(self.body)
            col_lay.addStretch(1)          # keeps cards at their natural height on short pages
            wrap.addWidget(col, 1)
            wrap.addStretch(0)
            sa.setWidget(body)
            outer.addWidget(sa, 1)
        else:
            body = QWidget()
            body.setObjectName("pageBody")
            self.body = QVBoxLayout(body)
            self.body.setContentsMargins(24, 4, 24, 16)
            self.body.setSpacing(10)
            outer.addWidget(body, 1)

    @property
    def prj(self):
        return self.win.prj

    def changed(self, key, value):
        self.prj.set(key, value)
        self.win.project_changed()

    def nav(self, back=None, nxt=None):
        row = QHBoxLayout()
        if back:
            b = QPushButton(f"← {back[1]}")
            b.clicked.connect(lambda: self.win.go(back[0]))
            row.addWidget(b)
        row.addStretch(1)
        if nxt:
            n = QPushButton(f"Next: {nxt[1]} →")
            n.clicked.connect(lambda: self.win.go(nxt[0]))
            row.addWidget(n)
        self.body.addLayout(row)

    def refresh(self):
        pass


class RunBar(QFrame):
    """Run button, status pill, progress, and links to the log and output folder."""

    def __init__(self, page, step, run_text, note=""):
        super().__init__()
        self.setObjectName("card")
        self.page, self.step = page, step
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(12)
        self.run = QPushButton(" " + run_text)
        self.run.setObjectName("primary")
        self.run.setIcon(icon("play", "#ffffff", 14))
        self.run.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run.clicked.connect(lambda: page.win.run(step))
        lay.addWidget(self.run)
        self.stop = QPushButton(" Stop")
        self.stop.setIcon(icon("stop", "#b91c1c", 12))
        self.stop.clicked.connect(page.win.stop_job)
        lay.addWidget(self.stop)
        mid = QVBoxLayout()
        mid.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.pill_box = QHBoxLayout()
        top.addLayout(self.pill_box)
        top.setAlignment(self.pill_box, Qt.AlignmentFlag.AlignVCenter)
        self.text = label("", "small", wrap=True)
        top.addWidget(self.text, 1)
        mid.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        mid.addWidget(self.bar)
        lay.addLayout(mid, 1)
        log = QPushButton("Log")
        log.setObjectName("flat")
        log.setIcon(icon("log", "#2563eb", 13))
        log.setToolTip("Show what the script printed")
        log.clicked.connect(page.win.show_log)
        lay.addWidget(log)
        folder = QPushButton("Folder")
        folder.setObjectName("flat")
        folder.setIcon(icon("folder", "#2563eb", 13))
        folder.setToolTip("Open this step's output folder")
        folder.clicked.connect(lambda: show_in_folder(page.prj.out(step)["dir"]) if page.prj.folder else None)
        lay.addWidget(folder)
        self.note = note
        self.set_idle(core.Status("ready", "Ready"))

    def set_idle(self, st):
        clear(self.pill_box)
        self.pill_box.addWidget(pill(st.text, st.state))
        self.text.setText(st.detail or self.note)
        self.bar.hide()
        self.stop.hide()
        busy = self.page.win.runner.busy()
        self.run.setEnabled(st.state not in ("blocked", "skipped") and not busy)
        self.run.setToolTip("Another step is running" if busy else (st.detail if st.state == "blocked" else ""))

    def set_running(self, pct, text):
        clear(self.pill_box)
        self.pill_box.addWidget(pill("Running", "running"))
        self.text.setText(text)
        self.bar.show()
        self.bar.setValue(pct)
        self.stop.show()
        self.run.setEnabled(False)


class StepPage(Page):
    """Settings, a run bar and a results area that is rebuilt when the step's status changes."""
    run_text, note, group = "", "", ""

    def __init__(self, win, step, title, lead, help_target, settings_title="Settings", settings_sub=None):
        super().__init__(win, step, title, lead, help_target)
        self.block = SettingsBlock(settings_for(self.group), self.prj.get, self.changed, win.help,
                                   settings_title, settings_sub)
        self.body.addWidget(self.block)
        self.extra()
        self.runbar = RunBar(self, step, self.run_text, self.note)
        self.body.addWidget(self.runbar)
        self.banner = Banner()
        self.body.addWidget(self.banner)
        self.results = QVBoxLayout()
        self.results.setSpacing(12)
        self.body.addLayout(self.results)
        self._key = None

    def extra(self):
        pass

    def status(self):
        return core.status(self.prj, self.step)

    def refresh(self):
        self.block.load(self.prj.get)
        st = self.status()
        job = self.win.job_step()
        if job == self.step:
            self.runbar.set_running(*self.win.job_progress)
        else:
            self.runbar.set_idle(st)
        run = self.prj.data["runs"].get(self.step, {})
        key = (st.state, run.get("finished"), self.prj.folder)
        if key != self._key:
            self._key = key
            clear(self.results)
            self.banner.hide()
            if st.state == "failed":
                self.banner.show_msg("bad", f"<b>The last run failed.</b> {st.detail or ''}<br/>"
                                            "Open the log for details, fix the cause and run again.")
            elif st.state in ("done", "outdated"):
                if st.state == "outdated":
                    self.banner.show_msg("warn", "<b>Out of date.</b> Inputs or settings changed since this "
                                                 "result was made. Run again to update it.")
                self.show_results()

    def show_results(self):
        pass


def tiles_grid(tiles, cols=3):
    g = QGridLayout()
    g.setSpacing(10)
    for i, t in enumerate(tiles):
        g.addWidget(t, i // cols, i % cols)
    for c in range(cols):
        g.setColumnStretch(c, 1)
    return g


# ---- 1 Maps ------------------------------------------------------------------------------

class MapsPage(Page):
    def __init__(self, win):
        super().__init__(win, "maps", "Choose the two maps",
                         "The base is the scan you keep. The donor is the scan you take better areas from. "
                         "Both must be trained Gaussian splats of the same place; they can come from different "
                         "days and do not need to line up.", "maps")
        self.banner = Banner()
        self.body.addWidget(self.banner)
        c = Card("Project", "The project folder holds this merge's settings and every result, so you can close "
                            "the app and carry on later.")
        self.f_folder = PathRow("project_folder", "folder", win.help, required=True,
                                placeholder="An empty folder, or a folder with an existing project")
        self.f_folder.changed.connect(self.set_folder)
        c.add(self.f_folder)
        row = QHBoxLayout()
        lab = label("Project name")
        lab.setMinimumWidth(150)
        lab.setToolTip(field_tip("project_name"))
        row.addWidget(lab)
        self.f_name = QLineEdit()
        self.f_name.setPlaceholderText("For example: F7B1 old into new")
        self.f_name.setToolTip(field_tip("project_name"))
        self.f_name.editingFinished.connect(self.set_name)
        row.addWidget(self.f_name, 1)
        sug = QPushButton("Use a new folder in ScanMerge\\work")
        sug.setToolTip("Creates a folder named after the project under ScanMerge\\work")
        sug.clicked.connect(self.suggest_folder)
        row.addWidget(sug)
        row.addWidget(HelpButton(field_help("project_name"), field_tip("project_name"), win.help))
        c.add(row)
        self.body.addWidget(c)

        self.rows = {}
        for role, title, sub in (
                ("base", "Base map: the scan you keep",
                 "The result keeps this scan's position, and everything outside your areas comes from it."),
                ("donor", "Donor map: the scan you take areas from",
                 "Areas you draw are filled from this scan. It is moved onto the base automatically, so its "
                 "position, rotation and up axis do not matter.")):
            card = Card(title, sub)
            fill = QPushButton(" Fill in from a scan folder…")
            fill.setIcon(icon("search", "#334155", 14))
            fill.setToolTip(tip_html("Fill in from a scan folder",
                                     "Pick the scanner's folder for this scan. The app looks inside (and next to "
                                     "it) for the splat, the walking path and the photos, and fills in what it "
                                     "finds."))
            fill.clicked.connect(lambda _=False, r=role: self.fill_from_folder(r))
            card.head.addWidget(fill)
            r = {"splat": PathRow("splat", "file", win.help, required=True,
                                  file_filter="Gaussian splats (*.ply *.splat);;All files (*)",
                                  placeholder="A .ply or .splat file")}
            card.add(r["splat"])
            opt = Collapsible("Optional: scan folder, walking path, photos and name")
            r["folder"] = PathRow("folder", "folder", win.help)
            r["path"] = PathRow("path", "file", win.help, file_filter="Poses (*.csv *.txt);;All files (*)",
                                placeholder="project_data\\poses.csv in the raw scan folder")
            r["photos"] = PathRow("photos", "folder", win.help, placeholder="Folder with img_traj.csv")
            r["las"] = PathRow("las", "file", win.help, file_filter="LiDAR map (*.las);;All files (*)",
                               placeholder="map.las in the raw scan folder")
            for k in ("folder", "path", "las", "photos"):
                opt.add(r[k])
            nrow = QHBoxLayout()
            nl = label("Display name")
            nl.setMinimumWidth(150)
            nl.setToolTip(field_tip("label"))
            nrow.addWidget(nl)
            r["label"] = QLineEdit()
            r["label"].setToolTip(field_tip("label"))
            r["label"].editingFinished.connect(lambda rr=role: self.set_field(rr, "label", self.rows[rr]["label"].text().strip()))
            nrow.addWidget(r["label"], 1)
            nrow.addWidget(HelpButton(field_help("label"), field_tip("label"), win.help))
            opt.add(nrow)
            card.add(opt)
            r["opt"] = opt
            for k in ("splat", "folder", "path", "las", "photos"):
                r[k].changed.connect(lambda v, rr=role, kk=k: self.set_field(rr, kk, v))
            self.rows[role] = r
            self.body.addWidget(card)
        self.nav(nxt=("align", "Align"))

    def set_folder(self, v):
        if not v:
            return
        p = Path(v)
        if str(p) != self.prj.folder and self.win.runner.busy():
            QMessageBox.information(self, "Busy", "A step is running and writes into the current project folder. "
                                                  "Wait for it to finish, or stop it, before changing the folder.")
            self.f_folder.set_text(self.prj.folder)
            return
        if (p / core.PROJECT_FILE).is_file() and str(p) != self.prj.folder:
            other = core.load_json(p / core.PROJECT_FILE) or {}
            if QMessageBox.question(self, "Open existing project?",
                                    f"This folder already has a ScanMerge project ({other.get('name') or p.name}).\n\n"
                                    "Open it instead? Choosing No keeps your current project and picks another folder."
                                    ) == QMessageBox.StandardButton.Yes:
                if not self.win.open_project(p / core.PROJECT_FILE):
                    self.f_folder.set_text(self.prj.folder)
            else:
                self.f_folder.set_text(self.prj.folder)
            return
        self.prj.data["folder"] = str(p)
        self.win.project_changed()

    def set_name(self):
        self.prj.data["name"] = self.f_name.text().strip()
        self.win.project_changed()

    def suggest_folder(self):
        name = self.f_name.text().strip() or "merge"
        base = core.ROOT / "work" / slug(name)
        p, i = base, 2
        while (p.exists() and any(p.iterdir())) and not (p / core.PROJECT_FILE).is_file():
            p = Path(f"{base}-{i}")
            i += 1
        self.f_folder.set_text(str(p))
        self.set_folder(str(p))

    def set_field(self, role, key, value):
        self.prj.map(role)[key] = value
        if key == "folder" and value and Path(value).is_dir():
            self.autofill(role, value, quiet=True)
        self.win.project_changed()

    def fill_from_folder(self, role):
        start = self.prj.map(role).get("folder") or self.prj.map(role).get("splat") or str(core.ROOT.parent)
        folder = QFileDialog.getExistingDirectory(self, "Choose the scan folder", start)
        if folder:
            self.prj.map(role)["folder"] = str(Path(folder))
            self.autofill(role, folder, quiet=False)
            self.win.project_changed()

    def autofill(self, role, folder, quiet):
        self.win.setCursor(Qt.CursorShape.WaitCursor)
        try:
            found = core.find_in_folder(folder)
        finally:
            self.win.unsetCursor()
        m = self.prj.map(role)
        msg = []
        if found["splats"] and (not quiet or not m["splat"]):
            pick = found["splats"][0]
            if len(found["splats"]) > 1 and not quiet:
                names = [str(Path(s)) for s in found["splats"]]
                pick, ok = QInputDialog.getItem(self, "Choose the splat",
                                                f"{len(names)} splats were found. Which one is the {role} map?",
                                                names, 0, False)
                if not ok:
                    pick = m["splat"] or ""
            if pick:
                m["splat"] = pick
                msg.append("the splat")
        if found["paths"] and (not quiet or not m["path"]):
            m["path"] = found["paths"][0]
            msg.append("the walking path")
        if found["las"] and (not quiet or not m.get("las")):
            m["las"] = found["las"][0]
            msg.append("the LiDAR map")
        if found["photos"] and (not quiet or not m["photos"]):
            m["photos"] = found["photos"][0]
            msg.append(f"{core.count_photos(found['photos'][0]):,} photos")
        if not quiet:
            if msg:
                self.banner.show_msg("good", f"Found {', '.join(msg)} for the {role} map.")
            else:
                self.banner.show_msg("warn", "No splat, walking path or photos were found in that folder. "
                                             "Choose the splat file directly.")
            self._banner_until = True

    def refresh(self):
        p = self.prj
        self.f_folder.set_text(p.folder)
        self.f_folder.set_status("ok" if p.folder else "info",
                                 "Saved automatically as you work." if p.folder else
                                 "Needed before any step can run.")
        self.f_name.setText(p.data.get("name", ""))
        for role in ("base", "donor"):
            m, r = p.map(role), self.rows[role]
            for k in ("splat", "folder", "path", "las", "photos"):
                r[k].set_text(m.get(k, ""))
            lf = m.get("las")
            if lf:
                n = core.las_points(lf)
                note = " Not needed for the base: its walking path is already in its frame." if role == "base" else \
                    " Used to place this scan's walking path (Areas page)."
                r["las"].set_status("ok" if n else "error",
                                    (f"LiDAR map with {n:,} points." + note) if n else "Not a readable .las file.")
            else:
                r["las"].set_status("info", "")
            r["label"].setText(m.get("label", ""))
            r["label"].setPlaceholderText(p.label(role))
            info = core.inspect_splat(m["splat"])
            if info["ok"]:
                r["splat"].set_status("ok", info["summary"])
            elif info["error"]:
                r["splat"].set_status("error", info["error"])
            else:
                r["splat"].set_status("info", "Required.")
            f = m.get("folder")
            r["folder"].set_status(*(("ok", "Folder found.") if f and Path(f).is_dir() else
                                     ("error", "Folder not found.") if f else ("info", "")))
            pf = m.get("path")
            if pf and Path(pf).is_file():
                n = len(core.read_path(pf, max_points=10 ** 9))
                note = "" if role == "base" else " Drawn on the map once placed with the LiDAR map (Areas page)."
                r["path"].set_status("ok" if n else "warn", (f"{n:,} positions." if n else "No positions found in this file.") + note)
            else:
                r["path"].set_status("error", "File not found.") if pf else r["path"].set_status("info", "")
            ph = m.get("photos")
            if ph:
                n = core.count_photos(ph)
                r["photos"].set_status("ok" if n else "error",
                                       f"{n:,} photos with poses. Kept for the timeline viewer (to-do)." if n
                                       else "No img_traj.csv in this folder.")
            else:
                r["photos"].set_status("info", "")
            if any(m.get(k) for k in ("folder", "path", "las", "photos", "label")):
                r["opt"].set_open(True)
        probs = core.maps_problems(p)
        if not getattr(self, "_banner_until", False):
            if probs:
                self.banner.show_msg("info", "To start, " + ", ".join(probs) + ".")
            else:
                self.banner.show_msg("good", "<b>Both maps are ready.</b> Next, align the donor to the base.")
        self._banner_until = False


# ---- 2 Align -----------------------------------------------------------------------------

class AlignPage(StepPage):
    run_text, group = "Align donor to base", "align"
    note = "Usually takes 1 to 3 minutes. No control points are needed."

    def __init__(self, win):
        super().__init__(win, "align", "Line the donor up with the base",
                         "The app finds the donor's up axis, rotation and position from the walls, floors and "
                         "ceilings both scans share, then refines the fit until the surfaces sit on top of each "
                         "other.", "align",
                         settings_sub="The defaults work for most indoor scans.")
        self.nav(back=("maps", "Maps"), nxt=("colour", "Colours"))

    def extra(self):
        self.pre = PrealignCard(self)
        self.body.addWidget(self.pre)

    def refresh(self):
        super().refresh()
        self.pre.refresh()

    def show_results(self):
        o = self.prj.out("align")
        a = core.load_json(o["json"])
        if not a:
            return
        m, c = a["metrics"], a["coarse"]
        med, noise = m["median_abs_cm"], m.get("noise_floor_median_abs_cm", 0)
        spread = m.get("restart_spread_mm")
        ratio = c["match_score"] / max(c["next_best_score"], 1e-9)
        lmax, lmed = m.get("local_offset_max_cm", 0), m.get("local_offset_median_cm", 0)
        cell = a.get("settings", {}).get("offset_cell", 2.0)
        problems = []
        if ratio < 1.5:
            problems.append(f"the best rotation is not clearly better than others (match {c['match_score']:.2f} "
                            f"vs {c['next_best_score']:.2f}); check the wall overlay")
        if spread is not None and spread > 5:
            problems.append(f"restarts land up to {spread:.0f} mm apart")
        if med - noise > 0.6:
            problems.append(f"surfaces are {med:.2f} cm apart, well above the base's own noise ({noise:.2f} cm)")
        if m["overlap_fraction_of_B"] < 0.2:
            problems.append(f"only {m['overlap_fraction_of_B']:.0%} of the donor overlaps the base")
        if problems:
            self.banner.show_msg("warn", "<b>Check this alignment.</b> " + "; ".join(problems).capitalize() + ".")
        else:
            extra = (f" Some areas are still off by up to {lmax:.1f} cm (see the offset map); keep "
                     "<i>Re-fit at each area</i> on when patching." if lmax > 2 else "")
            self.banner.show_msg("good", f"<b>Good alignment.</b> Where the scans overlap, their surfaces are "
                                         f"{med:.2f} cm apart (median), close to the base's own noise of "
                                         f"{noise:.2f} cm." + extra)
        t = [
            StatTile("Surface distance", f"{med:.2f} cm", f"median · noise floor {noise:.2f} cm",
                     "good" if med - noise < 0.6 else "warn",
                     "Median distance between the donor's and the base's surfaces where they overlap. It cannot go "
                     "below the noise floor: the same measure between two halves of the base itself."),
            StatTile("90% of surfaces within", f"{m['p90_abs_cm']:.2f} cm",
                     f"{m['within_1cm']:.0%} within 1 cm · {m['within_2cm']:.0%} within 2 cm", "neutral",
                     "Nine in ten matched surface points are closer than this. The rest are mostly edges, clutter "
                     "and things that changed between the scans."),
            StatTile("Overlap", f"{m['overlap_fraction_of_B']:.0%}", "of the donor lies within 10 cm of the base",
                     "good" if m["overlap_fraction_of_B"] >= 0.2 else "warn",
                     "How much of the donor has base surface next to it. Low values mean the scans cover different "
                     "places, or the alignment is wrong."),
            StatTile("Local offset", f"max {lmax:.1f} cm", f"median {lmed:.1f} cm over {m.get('local_offset_cells', 0)} "
                     f"areas of {cell:g} m", "good" if lmax < 2 else "warn",
                     "How far the donor would still need to move in each area to fit the base. Large values in "
                     "some areas mean one scan is slightly bent; the patch's local re-fit corrects this."),
            StatTile("Stability", "skipped" if spread is None else f"{spread:.1f} mm",
                     "restarts from 1° and 15 cm off", "neutral" if spread is None else ("good" if spread < 5 else "warn"),
                     "The fine fit was run again from wrong starting points. If they all land within a few "
                     "millimetres, the answer is reliable."),
            StatTile("Rotation found", f"{c['yaw_deg']:.1f}°", f"up axis {c['b_up']} · match {c['match_score']:.2f} "
                     f"vs {c['next_best_score']:.2f} elsewhere", "good" if ratio >= 1.5 else "warn",
                     "The turn around the vertical axis that best lines up the two wall maps, and how much better it "
                     "matched than any other angle."),
        ]
        self.results.addLayout(tiles_grid(t))
        fa, fb = c.get("a_storey_floor_ceiling"), c.get("b_storey_floor_ceiling")
        if fa and fb:
            by_hand = c.get("floors_by_hand") or {}
            how = []
            if by_hand.get("base") or by_hand.get("donor"):
                how.append("floors picked by hand")
            if c.get("mode") == "rough position given":
                how.append("started from your rough position")
            ar = c.get("areas") or {}
            if ar.get("base") or ar.get("donor"):
                how.append(f"matched only inside {ar.get('base', 0)} base and {ar.get('donor', 0)} donor area(s)")
            self.results.addWidget(label(
                f"<b>Floors matched:</b> the donor's floor at {fb[0]:.2f} m (ceiling {fb[1]:.2f} m, up axis "
                f"{c['b_up']}) on the base's floor at {fa[0]:.2f} m (ceiling {fa[1]:.2f} m)"
                + (f"; {', '.join(how)}" if how else "; found automatically") + ".", "small", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(Thumb(o["overlay"], "Walls from above: base in teal, donor in purple. They should lie on top "
                                          "of each other everywhere the scans overlap."))
        row.addWidget(Thumb(o["residual"], f"Leftover offset per {cell:g} m area, in mm: green is under 1 cm, red 2 cm "
                                           "or more. Arrows show the horizontal direction (×10)."))
        self.results.addLayout(row)


# ---- 3 Colours ---------------------------------------------------------------------------

class ColourPage(StepPage):
    run_text, group = "Match colours", "colour"
    note = "Takes under a minute."

    def __init__(self, win):
        super().__init__(win, "colour", "Match the donor's colours",
                         "Scans taken at different times see different light. This step measures the colour "
                         "difference on surfaces both scans share and corrects the whole donor, so patched areas "
                         "blend in.", "colour")
        self.nav(back=("align", "Align"), nxt=("areas", "Areas"))

    def refresh(self):
        super().refresh()
        if not self.prj.get("colour.enabled") and self.win.job_step() != "colour":
            self.banner.show_msg("info", "Colour matching is off. The patch uses the aligned donor with its own colours.")

    def show_results(self):
        o = self.prj.out("colour")
        c = core.load_json(o["json"])
        if not c:
            return
        b = c["median_abs_diff_before_255"]
        a = c["median_abs_diff_after_255"]
        g = c["donor_to_base_gain_offset_rgb"]
        br = c.get("mean_brightness_255")
        t = []
        if br:
            t.append(StatTile("Brightness (0 to 255)", f"{br['donor_before']:.0f} → {br['donor_after']:.0f}",
                              f"donor before → after · base {br['base']:.0f}", "good",
                              "Average brightness of the paired surface points."))
        t.append(StatTile("Typical colour difference", f"{sum(b) / 3:.1f} → {sum(a) / 3:.1f}",
                          "median, out of 255, before → after", "good" if sum(a) / 3 < 10 else "warn",
                          "Median difference between the two scans' colours on the same surfaces. Some difference "
                          "always remains from noise, reflections and changed lighting."))
        t.append(StatTile("Pairs measured", f"{c['pairs']:,}", "surface points seen by both scans", "neutral",
                          "Donor and base splats on the same surface, used to measure the difference."))
        t.append(StatTile("Correction", " ".join(f"{n}×{gg[0]:.3f}" for n, gg in zip("RGB", g)),
                          " ".join(f"{n} {gg[1] * 255:+.1f}" for n, gg in zip("RGB", g)), "neutral",
                          "Each colour channel of the donor is multiplied by the first number and shifted by the "
                          "second (out of 255)."))
        self.results.addLayout(tiles_grid(t, 4))
        self.results.addWidget(Thumb(o["map"], "Colour difference left after matching, per 2 m area. High numbers mean "
                                               "the lighting differed there (for example daylight against night near "
                                               "windows); one global correction cannot remove that.", max_h=380))


# ---- 4 Areas -----------------------------------------------------------------------------

TOOL_HINTS = {
    "select": "Click an area or viewpoint to select it. Drag corners to reshape, drag inside to move. "
              "Shift+click a corner to remove it; double-click an edge to add one. Delete removes the selection.",
    "polygon": "Click to place corners along walls or other natural edges. Click the first corner, double-click "
               "or press Enter to finish. Backspace removes the last corner; Esc cancels.",
    "rect": "Drag to draw a rectangle.",
    "view": "Press where the camera stands and drag toward what it should look at.",
}


class AreasPage(Page):
    def __init__(self, win):
        super().__init__(win, "areas", "Draw the areas to replace",
                         "Draw around the parts the donor shows better. Follow walls and other natural edges, and do "
                         "not cut through objects that changed between the scans.", "areas", scroll=False)
        self.level_i = 0
        self.meta = None
        self.hist, self.hpos = [], -1
        self.auto_started = False
        main = QHBoxLayout()
        main.setSpacing(14)
        self.body.addLayout(main, 1)

        # map side
        left = QFrame()
        left.setObjectName("card")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(10, 10, 10, 10)
        ll.setSpacing(8)
        tb = QHBoxLayout()
        tb.setSpacing(6)
        self.tools = QButtonGroup(self)
        self.tool_btns = {}
        for key, text, ic, sc in (("select", "Select", "select", "V"), ("polygon", "Polygon", "polygon", "P"),
                                  ("rect", "Rectangle", "rect", "R"), ("view", "Viewpoint", "camera", "C")):
            b = QToolButton()
            b.setObjectName("tool")
            b.setText(f" {text}")
            b.setIcon(icon(ic, "#1e293b", 14))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setCheckable(True)
            b.setToolTip(tip_html(f"{text} ({sc})", TOOL_HINTS[key]))
            b.clicked.connect(lambda _=False, k=key: self.map.set_tool(k))
            self.tools.addButton(b)
            self.tool_btns[key] = b
            tb.addWidget(b)
            QShortcut(QKeySequence(sc), self, activated=lambda k=key: self.map.set_tool(k))
        tb.addSpacing(10)
        for text, ic, fn, sc, tip in (("Fit", "fit", lambda: self.map.fit(), "F", "Show the whole map (F)"),
                                      ("Undo", "undo", self.undo, "Ctrl+Z", "Undo (Ctrl+Z)"),
                                      ("Redo", "redo", self.redo, "Ctrl+Y", "Redo (Ctrl+Y)")):
            b = QToolButton()
            b.setObjectName("tool")
            b.setIcon(icon(ic, "#1e293b", 14))
            b.setToolTip(tip)
            b.clicked.connect(fn)
            tb.addWidget(b)
            QShortcut(QKeySequence(sc), self, activated=fn)
            if text == "Undo":
                self.undo_btn = b
            if text == "Redo":
                self.redo_btn = b
        tb.addStretch(1)
        tb.addWidget(HelpButton("areas#drawing-tools", tip_html("Drawing tools", "How to draw, edit and delete areas "
                                                                "and viewpoints."), win.help))
        ll.addLayout(tb)
        self.hint = label(TOOL_HINTS["select"], "small", wrap=True)
        ll.addWidget(self.hint)
        self.map_banner = Banner()
        ll.addWidget(self.map_banner)
        self.map = MapView()
        self.map.setMinimumSize(400, 300)
        self.map.edited.connect(self.edited)
        self.map.selected.connect(self.on_selected)
        self.map.hover.connect(self.on_hover)
        self.map.tool_changed.connect(self.on_tool)
        ll.addWidget(self.map, 1)
        foot = QHBoxLayout()
        foot.addWidget(label("Scroll to zoom · right-drag or Space+drag to pan · the grid is 1 m (bold every 5 m)",
                             "small", wrap=True), 1)
        self.coords = label("", "small")
        self.coords.setFixedWidth(150)
        self.coords.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        foot.addWidget(self.coords)
        ll.addLayout(foot)
        main.addWidget(left, 1)

        # side panel
        side_scroll = QScrollArea()
        side_scroll.setWidgetResizable(True)
        side_scroll.setFixedWidth(345)
        side_scroll.setFrameShape(QFrame.Shape.NoFrame)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side = QWidget()
        side.setObjectName("pageBody")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 8, 0)
        sl.setSpacing(12)
        side_scroll.setWidget(side)
        main.addWidget(side_scroll)

        mc = Card("Map")
        self.level = self._combo_row(mc, "Level", "Which floor the map shows. New areas get this floor's height "
                                                  "range.", "areas#level")
        self.level.currentIndexChanged.connect(self.on_level)
        row = QHBoxLayout()
        lab = label("Donor on top")
        lab.setMinimumWidth(96)
        tip = tip_html("Donor on top", "Blends the aligned donor over the base. Slide back and forth to spot what "
                                       "is missing, blurry or changed in each scan.")
        lab.setToolTip(tip)
        row.addWidget(lab)
        row.addWidget(label("Base", "small"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setToolTip(tip)
        self.slider.valueChanged.connect(lambda v: self.map.set_donor_opacity(v / 100))
        row.addWidget(self.slider, 1)
        row.addWidget(label("Donor", "small"))
        row.addWidget(HelpButton("areas#donor-on-top", tip, win.help))
        mc.add(row)
        row = QHBoxLayout()
        lab = label("Walking path")
        lab.setMinimumWidth(96)
        ptip = tip_html("Walking path", "The base scanner's route, from the scan folder. Orange is on this level, "
                                        "grey dots are other levels. Useful to see what the scanner could see.")
        lab.setToolTip(ptip)
        row.addWidget(lab)
        self.path_sw = Switch()
        self.path_sw.setChecked(True)
        self.path_sw.setToolTip(ptip)
        self.path_sw.toggled.connect(self.map.set_show_path)
        row.addWidget(self.path_sw)
        self.path_note = label("", "small")
        row.addWidget(self.path_note, 1)
        row.addWidget(HelpButton("areas#walking-path", ptip, win.help))
        mc.add(row)
        row = QHBoxLayout()
        lab = label("Donor's path")
        lab.setMinimumWidth(96)
        dtip = tip_html("Donor's path", "The donor scanner's route, in purple dashes. It is placed once by lining up "
                                        "the donor's LiDAR map (map.las) with the base, which takes about 2 minutes.")
        lab.setToolTip(dtip)
        row.addWidget(lab)
        self.dpath_sw = Switch()
        self.dpath_sw.setChecked(True)
        self.dpath_sw.setToolTip(dtip)
        self.dpath_sw.toggled.connect(self.map.set_show_donor_path)
        row.addWidget(self.dpath_sw)
        self.dpath_btn = QPushButton("Place it")
        self.dpath_btn.setStyleSheet("padding: 4px 10px;")
        self.dpath_btn.setToolTip(dtip)
        self.dpath_btn.clicked.connect(lambda: self.win.run("dpath"))
        row.addWidget(self.dpath_btn)
        row.addStretch(1)
        row.addWidget(HelpButton("areas#donor-s-path", dtip, win.help))
        mc.add(row)
        self.dpath_note = label("", "small", wrap=True)
        mc.add(self.dpath_note)
        mrow = QHBoxLayout()
        self.map_btn = QPushButton(" Make maps")
        self.map_btn.setIcon(icon("refresh", "#334155", 13))
        self.map_btn.clicked.connect(lambda: self.win.run("map"))
        mrow.addWidget(self.map_btn)
        self.map_state = label("", "small", wrap=True)
        mrow.addWidget(self.map_state, 1)
        mc.add(mrow)
        self.map_bar = QProgressBar()
        self.map_bar.setTextVisible(False)
        self.map_bar.hide()
        mc.add(self.map_bar)
        sl.addWidget(mc)

        ac = Card("Areas")
        self.alist = QListWidget()
        self.alist.setMinimumHeight(110)
        self.alist.setMaximumHeight(170)
        self.alist.currentRowChanged.connect(lambda i: self.map.select("area", i) if i >= 0 else None)
        ac.add(self.alist)
        brow = QHBoxLayout()
        for text, ic, fn, tip in (("Delete", "delete", self.delete_area, "Delete the selected area"),
                                  ("Import…", "import", self.import_areas, "Add areas from a regions JSON file"),
                                  ("Export…", "export", self.export_areas, "Save the areas as a regions JSON file")):
            b = QPushButton(text)
            b.setStyleSheet("padding: 6px 8px;")
            b.setToolTip(tip)
            b.clicked.connect(fn)
            brow.addWidget(b)
        ac.add(brow)
        self.editor = QWidget()
        el = QGridLayout(self.editor)
        el.setContentsMargins(0, 6, 0, 0)
        el.setHorizontalSpacing(8)
        el.addWidget(label("Name"), 0, 0)
        self.a_name = QLineEdit()
        self.a_name.editingFinished.connect(self.rename_area)
        el.addWidget(self.a_name, 0, 1, 1, 2)
        ztip = tip_html("Height range", "Splats whose centre lies between the bottom and the top heights (and "
                                        "inside the outline) are replaced. New areas cover the whole level.")
        for r, (text, attr) in enumerate((("Bottom", "a_z0"), ("Top", "a_z1")), start=1):
            lb = label(text)
            lb.setToolTip(ztip)
            el.addWidget(lb, r, 0)
            sp = DSpin()
            sp.setRange(-1000, 1000)
            sp.setDecimals(2)
            sp.setSingleStep(0.05)
            sp.setSuffix(" m")
            sp.setKeyboardTracking(False)
            sp.setToolTip(ztip)
            sp.valueChanged.connect(self.set_area_z)
            setattr(self, attr, sp)
            el.addWidget(sp, r, 1)
        fitz = QPushButton("Use level")
        fitz.setStyleSheet("padding: 6px 8px;")
        fitz.setToolTip("Set the height range to the shown level (floor to ceiling plus the margins)")
        fitz.clicked.connect(self.area_to_level)
        el.addWidget(fitz, 1, 2)
        el.addWidget(HelpButton("areas#height-range", ztip, win.help), 2, 2, Qt.AlignmentFlag.AlignRight)
        self.a_info = label("", "small")
        el.addWidget(self.a_info, 3, 0, 1, 3)
        ac.add(self.editor)
        sl.addWidget(ac)

        vc = Card("Viewpoints")
        vc.add(label("Cameras for the Compare step's before-and-after images. Double-click one to look from it in "
                     "the 3D view.", "small", wrap=True))
        self.vlist = QListWidget()
        self.vlist.setMinimumHeight(80)
        self.vlist.setMaximumHeight(130)
        self.vlist.currentRowChanged.connect(lambda i: self.map.select("view", i) if i >= 0 else None)
        self.vlist.itemDoubleClicked.connect(lambda it: self.win.view_in_3d(self.prj.viewpoints[self.vlist.row(it)]))
        vc.add(self.vlist)
        vrow = QHBoxLayout()
        b = QPushButton(" Delete")
        b.setIcon(icon("delete", "#334155", 13))
        b.clicked.connect(self.delete_view)
        vrow.addWidget(b)
        b = QPushButton(" Suggest views")
        b.setIcon(icon("camera", "#334155", 13))
        b.setToolTip(tip_html("Suggest views", "Adds a viewpoint looking at each area on this level that has none, "
                                               "standing on the walking path where possible."))
        b.clicked.connect(self.suggest_views)
        vrow.addWidget(b)
        vc.add(vrow)
        sl.addWidget(vc)

        adv = SettingsBlock(settings_for("map") + settings_for("areas"), self.prj.get, self.changed_setting, win.help,
                            compact=True)
        for r in adv.rows.values():
            r.lab.setMinimumWidth(120)
            r.lab.setWordWrap(True)
            r.editor.setMinimumWidth(96)
        self.block = adv
        sl.addWidget(adv)
        sl.addStretch(1)
        self.tool_btns["select"].setChecked(True)

    def _combo_row(self, card, text, tip, target):
        row = QHBoxLayout()
        lab = label(text)
        lab.setMinimumWidth(60)
        t = tip_html(text, tip)
        lab.setToolTip(t)
        row.addWidget(lab)
        c = Combo()
        c.setToolTip(t)
        row.addWidget(c, 1)
        row.addWidget(HelpButton(target, t, self.win.help))
        card.add(row)
        return c

    # ---- data ------------------------------------------------------------------------------
    def changed_setting(self, key, value):
        self.prj.set(key, value)
        self.apply_level()
        self.win.project_changed()

    def cur_level(self):
        if self.meta and self.meta["storeys"]:
            return self.meta["storeys"][min(self.level_i, len(self.meta["storeys"]) - 1)]
        return None

    def apply_level(self):
        lv = self.cur_level()
        if lv:
            self.map.new_area_z = (lv["floor"] - self.prj.get("areas.margin_below"),
                                   lv["ceiling"] + self.prj.get("areas.margin_above"))
            self.map.view_heights = (lv["floor"] + self.prj.get("compare.eye_height"),
                                     lv["floor"] + self.prj.get("compare.target_height"))
        self.map.fov = self.prj.get("compare.fov")

    def load_map(self):
        o = self.prj.out("map") if self.prj.folder else None
        meta = core.load_json(o["meta"]) if o else None
        self.meta = meta
        self.level.blockSignals(True)
        self.level.clear()
        if meta:
            for i, s in enumerate(meta["storeys"]):
                self.level.addItem(f"{s['name']} ({s['floor']:+.2f} m)")
                self.level.setItemData(i, f"Floor at {s['floor']:+.2f} m, ceiling at {s['ceiling']:+.2f} m "
                                          f"({s['ceiling'] - s['floor']:.2f} m high)", Qt.ItemDataRole.ToolTipRole)
            self.level_i = min(self.level_i, len(meta["storeys"]) - 1)
            self.level.setCurrentIndex(self.level_i)
        self.level.blockSignals(False)
        self.show_level(fit=True)

    def show_level(self, fit=False):
        lv = self.cur_level()
        d = self.prj.out("map")["dir"] if self.prj.folder else None
        if lv and d:
            self.map.set_maps(d / lv["base"], d / lv["donor"] if lv.get("donor") else None, self.meta)
        else:
            self.map.set_maps(None, None, None)
        has_donor = bool(lv and lv.get("donor"))
        self.slider.setEnabled(has_donor)
        self.slider.setToolTip(self.slider.toolTip() if has_donor else "Run Align (and Colours) first, then update the maps.")
        self.map.set_level(lv)
        self.apply_level()
        if fit:
            QTimer.singleShot(0, self.map.fit)

    def load_path(self):
        pf = self.prj.map("base").get("path")
        pts = []
        if pf and Path(pf).is_file():
            try:
                pts = core.read_path(pf)
            except OSError:
                pts = []
        if pts and self.meta:
            x0, y0 = self.meta["x0"], self.meta["y0"]
            x1, y1 = x0 + self.meta["width"] * self.meta["px"], y0 + self.meta["height"] * self.meta["px"]
            inside = sum(1 for _, x, y, _z in pts if x0 <= x <= x1 and y0 <= y <= y1) / len(pts)
            if inside < 0.5:
                self.path_note.setText("doesn't line up with the splat; hidden")
                pts = []
            else:
                self.path_note.setText("orange: this level")
        elif not pf:
            self.path_note.setText("add it on the Maps page")
        self.path_sw.setEnabled(bool(pts))
        self.map.set_path(pts)

    def refresh(self):
        prj = self.prj
        self.block.load(prj.get)
        self.map.set_data(prj.regions, prj.viewpoints)
        if not self.hist:
            self.hist, self.hpos = [core.snapshot(prj)], 0
        if self.meta is None or getattr(self, "_meta_for", None) != (prj.folder, self._map_mtime()):
            self._meta_for = (prj.folder, self._map_mtime())
            self.load_map()
            self.load_path()
        self.update_lists()
        self.update_map_state()
        self.update_dpath(read=True)
        self.undo_btn.setEnabled(self.hpos > 0)
        self.redo_btn.setEnabled(self.hpos < len(self.hist) - 1)

    def _map_mtime(self):
        if not self.prj.folder:
            return None
        return core.stamp(self.prj.out("map")["meta"])[2]

    def update_map_state(self):
        busy = self.win.job_step()
        st = core.status(self.prj, "map")
        if busy == "map":
            pct, text = self.win.job_progress
            self.map_bar.show()
            self.map_bar.setValue(pct)
            self.map_state.setText(text)
            self.map_btn.setEnabled(False)
            self.map_banner.show_msg("info", "Making the top-down maps…")
            return
        self.map_bar.hide()
        self.map_btn.setEnabled(st.state not in ("blocked",) and not busy)
        if st.state == "blocked":
            self.map_state.setText("Choose both maps and a project folder first.")
            self.map_banner.show_msg("info", "Choose the maps on the Maps page first.")
        elif self.meta is None:
            self.map_btn.setText(" Make maps")
            self.map_state.setText("Takes a few seconds.")
            self.map_banner.show_msg("info", "No map yet. Click <b>Make maps</b> in the panel on the right; it "
                                             "takes a few seconds.")
            if not self.auto_started and not busy and self.isVisible():
                self.auto_started = True
                QTimer.singleShot(200, lambda: None if self.win.runner.busy() else self.win.run("map"))
        else:
            self.map_banner.hide()
            if st.state == "outdated":
                self.map_btn.setText(" Update maps")
                newer = Path(self.prj.patch_donor()).is_file() and not any(s.get("donor") for s in self.meta["storeys"])
                self.map_state.setText("The aligned donor is ready: update to see it here." if newer
                                       else "The scans or map settings changed since these maps were made.")
            elif st.state == "failed":
                self.map_btn.setText(" Make maps")
                self.map_state.setText("Making the maps failed; see the log.")
            else:
                self.map_btn.setText(" Remake maps")
                lv = self.cur_level()
                self.map_state.setText("Up to date." + ("" if lv and lv.get("donor") else
                                                        " Donor layer appears after Align."))

    def update_jobs(self):
        """Called while a job runs: refresh the map and donor-path status lines."""
        self.update_map_state()
        self.update_dpath(read=False)

    def update_dpath(self, read=True):
        busy = self.win.job_step()
        if busy == "dpath":
            pct, text = self.win.job_progress
            self.dpath_btn.setEnabled(False)
            self.dpath_note.setText(f"Placing the donor's path… {pct}% · {text}")
            return
        st = core.status(self.prj, "dpath") if self.prj.folder else core.Status("blocked", "")
        self.dpath_btn.setEnabled(st.state != "blocked" and not busy)
        if not read:
            return
        pts = []
        if st.state in ("done", "outdated"):
            try:
                pts = core.read_path(self.prj.out("dpath")["path"])
            except OSError:
                pts = []
            med = ((core.load_json(self.prj.out("dpath")["json"]) or {}).get("metrics") or {}).get("median_abs_cm")
            self.dpath_btn.setText("Place again")
            self.dpath_note.setText(
                ("Placed" + (f": the LiDAR maps agree to {med:.1f} cm." if med else ".") + " Purple dashes: this level.")
                if st.state == "done" else "The scans changed since it was placed. Click Place again.")
        elif st.state == "blocked":
            self.dpath_btn.setText("Place it")
            self.dpath_note.setText("Needs the donor's LiDAR map (map.las) and walking path; add them on the Maps "
                                    "page.")
        elif st.state == "failed":
            self.dpath_btn.setText("Place it")
            self.dpath_note.setText("Placing failed; see the log.")
        else:
            self.dpath_btn.setText("Place it")
            self.dpath_note.setText("Lines up the donor's LiDAR map with the base. Takes about 2 minutes, once.")
        self.dpath_sw.setEnabled(bool(pts))
        self.map.set_donor_path(pts)

    def update_lists(self):
        prj = self.prj
        kind, sel = self.map.sel
        self.alist.blockSignals(True)
        self.alist.clear()
        for i, r in enumerate(prj.regions):
            it = QListWidgetItem(QIcon(dot_pixmap(AREA_COLOURS[i % len(AREA_COLOURS)])),
                                 f"{r['name']}   {core.polygon_area(r['polygon']):.1f} m²   "
                                 f"{r['z'][0]:+.2f} to {r['z'][1]:+.2f} m")
            self.alist.addItem(it)
        self.alist.setCurrentRow(sel if kind == "area" else -1)
        self.alist.blockSignals(False)
        self.vlist.blockSignals(True)
        self.vlist.clear()
        for v in prj.viewpoints:
            self.vlist.addItem(QListWidgetItem(QIcon(icon("camera", "#0f172a", 14)), f"{v['name']}   at "
                                               f"({v['eye'][0]:.1f}, {v['eye'][1]:.1f}) m"))
        self.vlist.setCurrentRow(sel if kind == "view" else -1)
        self.vlist.blockSignals(False)
        r = prj.regions[sel] if kind == "area" and 0 <= sel < len(prj.regions) else None
        self.editor.setVisible(r is not None)
        if r:
            self.a_name.setText(r["name"])
            for sp, v in ((self.a_z0, r["z"][0]), (self.a_z1, r["z"][1])):
                sp.blockSignals(True)
                sp.setValue(v)
                sp.blockSignals(False)
            self.a_info.setText(f"{core.polygon_area(r['polygon']):.1f} m², {len(r['polygon'])} corners")

    def edited(self):
        self.hist = self.hist[:self.hpos + 1] + [core.snapshot(self.prj)]
        self.hpos = len(self.hist) - 1
        self.update_lists()
        self.undo_btn.setEnabled(True)
        self.redo_btn.setEnabled(False)
        self.win.project_changed(rebuild_map=False)

    def restore(self, i):
        self.hpos = i
        snap = copy.deepcopy(self.hist[i])
        self.prj.regions[:] = snap["regions"]
        self.prj.viewpoints[:] = snap["viewpoints"]
        self.map.sel = ("", -1)
        self.map.set_data(self.prj.regions, self.prj.viewpoints)
        self.update_lists()
        self.undo_btn.setEnabled(self.hpos > 0)
        self.redo_btn.setEnabled(self.hpos < len(self.hist) - 1)
        self.win.project_changed(rebuild_map=False)

    def undo(self):
        if self.hpos > 0:
            self.restore(self.hpos - 1)

    def redo(self):
        if self.hpos < len(self.hist) - 1:
            self.restore(self.hpos + 1)

    # ---- events ----------------------------------------------------------------------------
    def on_level(self, i):
        self.level_i = max(i, 0)
        self.show_level()

    def on_selected(self, kind, i):
        self.update_lists()

    def on_hover(self, w):
        self.coords.setText("" if w is None else f"x {w[0]:.2f} m   y {w[1]:.2f} m")

    def on_tool(self, tool):
        self.tool_btns[tool].setChecked(True)
        self.hint.setText(TOOL_HINTS[tool])
        self.map.setFocus()

    def rename_area(self):
        kind, i = self.map.sel
        if kind == "area" and self.a_name.text().strip() and self.prj.regions[i]["name"] != self.a_name.text().strip():
            self.prj.regions[i]["name"] = self.a_name.text().strip()
            self.map.rebuild()
            self.edited()

    def set_area_z(self, _=None):
        kind, i = self.map.sel
        if kind != "area":
            return
        z0, z1 = self.a_z0.value(), self.a_z1.value()
        if z1 <= z0:
            return
        self.prj.regions[i]["z"] = [round(z0, 3), round(z1, 3)]
        self.map.rebuild()
        self.edited()

    def area_to_level(self):
        kind, i = self.map.sel
        if kind == "area" and self.cur_level():
            self.prj.regions[i]["z"] = [round(v, 3) for v in self.map.new_area_z]
            self.map.rebuild()
            self.edited()

    def delete_area(self):
        if self.map.sel[0] == "area":
            self.map.delete_selected()

    def delete_view(self):
        if self.map.sel[0] == "view":
            self.map.delete_selected()

    def import_areas(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import areas", self.prj.folder, "Regions (*.json)")
        if not p:
            return
        d = core.load_json(p)
        regs = (d or {}).get("regions") if isinstance(d, dict) else None
        if not regs:
            QMessageBox.warning(self, "Import areas", "That file has no 'regions' list.")
            return
        good, bad = [], 0
        for r in regs if isinstance(regs, list) else []:
            try:
                poly = [[float(x), float(y)] for x, y in r["polygon"]]
                z0, z1 = (float(v) for v in r["z"])
                if len(poly) < 3 or not z0 < z1 or not all(map(math.isfinite, [z0, z1] + sum(poly, []))):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                bad += 1
                continue
            name = str(r.get("name") or "").strip() or self.map.next_name("Area", self.prj.regions + good)
            good.append({"name": name, "polygon": poly, "z": [z0, z1]})
        if not good:
            QMessageBox.warning(self, "Import areas", f"None of the {bad} entries in that file is a usable area "
                                                      "(an outline of 3 or more corners and a bottom below the top).")
            return
        self.prj.regions.extend(good)
        self.map.set_data(self.prj.regions, self.prj.viewpoints)
        self.edited()
        if bad:
            QMessageBox.information(self, "Import areas", f"Imported {len(good)} area{'s' * (len(good) != 1)}. "
                                                          f"{bad} entr{'ies were' if bad != 1 else 'y was'} skipped: each "
                                                          "area needs an outline of 3 or more corners and a bottom "
                                                          "below the top.")

    def export_areas(self):
        if not self.prj.regions:
            return
        p, _ = QFileDialog.getSaveFileName(self, "Export areas", str(Path(self.prj.folder or ".") / "regions.json"),
                                           "Regions (*.json)")
        if p:
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"regions": self.prj.regions}, f, indent=1)

    def suggest_views(self):
        lv = self.cur_level()
        if not lv:
            return
        added = 0
        for r in self.prj.regions:
            if not overlaps(r["z"], lv):
                continue
            cx, cy = centroid(r["polygon"])
            if any(abs(v["target"][0] - cx) < 0.5 and abs(v["target"][1] - cy) < 0.5 for v in self.prj.viewpoints):
                continue
            best = None
            for _, x, y, z in self.map.path_pts:
                if lv["floor"] - 0.5 <= z <= lv["ceiling"] + 0.5:
                    d = math.hypot(x - cx, y - cy)
                    if 2.0 <= d <= 9.0 and (best is None or abs(d - 4) < abs(best[0] - 4)):
                        best = (d, x, y)
            if best:
                ex, ey = best[1], best[2]
            else:
                mx = self.meta["x0"] + self.meta["width"] * self.meta["px"] / 2 if self.meta else cx - 1
                my = self.meta["y0"] + self.meta["height"] * self.meta["px"] / 2 if self.meta else cy
                d = math.hypot(mx - cx, my - cy) or 1
                ex, ey = cx + 3.5 * (mx - cx) / d, cy + 3.5 * (my - cy) / d
            ez, tz = self.map.view_heights
            self.prj.viewpoints.append({"name": self.map.next_name("View", self.prj.viewpoints),
                                        "eye": [round(ex, 3), round(ey, 3), round(ez, 3)],
                                        "target": [round(cx, 3), round(cy, 3), round(tz, 3)]})
            added += 1
        if added:
            self.map.set_data(self.prj.regions, self.prj.viewpoints)
            self.edited()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.update_map_state)


# ---- 5 Patch ------------------------------------------------------------------------------

class PatchPage(StepPage):
    run_text, group = "Build merged splat", "patch"
    note = "Usually takes under a minute."

    def __init__(self, win):
        super().__init__(win, "patch", "Build the merged splat",
                         "Inside each area the base's splats are removed and the donor's are added; outside, "
                         "the base stays as it is. Nothing is retrained, so this takes seconds.", "patch")
        self.nav(back=("areas", "Areas"), nxt=("polish", "Polish"))

    def extra(self):
        self.summary = Card("What goes into the merge")
        self.sum_text = label("", wrap=True)
        self.sum_text.setTextFormat(Qt.TextFormat.RichText)
        self.summary.add(self.sum_text)
        edit = QPushButton("Edit the areas")
        edit.setObjectName("flat")
        edit.clicked.connect(lambda: self.win.go("areas"))
        self.summary.head.addWidget(edit)
        self.body.addWidget(self.summary)

    def refresh(self):
        super().refresh()
        p = self.prj
        donor = Path(p.patch_donor())
        n_area = sum(core.polygon_area(r["polygon"]) for r in p.regions)
        self.sum_text.setText(
            f"<b>Base:</b> {p.label('base')}<br/>"
            f"<b>Donor:</b> {p.label('donor')}, {'aligned and colour-matched' if p.get('colour.enabled') else 'aligned'}"
            f"{'' if donor.is_file() else ' <span style=\"color:#b45309\">(not made yet)</span>'}<br/>"
            f"<b>Areas:</b> {len(p.regions)} ({n_area:.1f} m² in total)<br/>"
            f"<b>Output:</b> {p.out('patch')['ply'] if p.folder else 'set a project folder first'}")

    def show_results(self):
        o = self.prj.out("patch")
        r = core.load_json(o["json"])
        if not r:
            return
        regs = r.get("regions", [])
        removed = sum(x.get("base_removed", 0) for x in regs)
        added = sum(x.get("donor_added", 0) for x in regs)
        total = r.get("total")
        skipped = [x for x in regs if x.get("skipped")]
        if skipped and self.banner.isHidden():          # an 'out of date' warning stays on top
            self.banner.show_msg("warn", f"<b>{len(skipped)} area{'s were' if len(skipped) > 1 else ' was'} skipped</b>, "
                                         "so the base is kept there:<br/>"
                                         + "<br/>".join(f"· {html.escape(x['name'])}: {html.escape(x['skipped'])}"
                                                        for x in skipped)
                                         + "<br/>Check the area's level and outline.")
        t = [StatTile("Areas patched", f"{len(regs) - len(skipped)} of {len(regs)}", "",
                      "warn" if skipped else "good"),
             StatTile("Taken out of the base", f"{removed:,}", "splats", "neutral"),
             StatTile("Added from the donor", f"{added:,}", "splats", "neutral"),
             StatTile("Merged splat", f"{total:,}" if total else "–", "splats in total", "neutral")]
        self.results.addLayout(tiles_grid(t, 4))
        tbl = QTableWidget(len(regs), 5)
        tbl.setHorizontalHeaderLabels(["Area", "Base removed", "Donor added", "Large seam splats dropped", "Local re-fit"])
        tbl.verticalHeader().hide()
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        for i, x in enumerate(regs):
            refit = x.get("local_refit_shift_mm")
            vals = [x["name"], f"{x.get('base_removed', 0):,}", f"{x.get('donor_added', 0):,}",
                    f"{x.get('base_big_dropped', 0) + x.get('donor_big_dropped', 0):,}",
                    "skipped (hover for why)" if x.get("skipped") else
                    f"moved {refit[0]:.1f} mm (max {refit[1]:.1f})" if refit else str(x.get("local_refit", "off"))]
            for j, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if x.get("skipped"):
                    item.setToolTip(x["skipped"])
                    item.setForeground(QColor("#b45309"))
                tbl.setItem(i, j, item)
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        tbl.setMaximumHeight(42 + 30 * max(len(regs), 1))
        self.results.addWidget(tbl)
        row = QHBoxLayout()
        row.addWidget(label(f"Saved as {o['ply']}", "small"), 1)
        b = QPushButton(" Show in folder")
        b.setIcon(icon("folder", "#334155", 13))
        b.clicked.connect(lambda: show_in_folder(o["ply"]))
        row.addWidget(b)
        self.results.addLayout(row)


# ---- 6 Polish ------------------------------------------------------------------------------

class PolishPage(StepPage):
    run_text, group = "Polish the seams", "polish"
    note = "Trains only the splats near the seams, on the GPU. Usually 1 to 2 minutes."

    def __init__(self, win):
        super().__init__(win, "polish", "Blend the seams",
                         "A short training run on the splats near each area's edge only, so the two scans blend "
                         "instead of meeting at a hard line. It learns from renders of both scans, so no photos are "
                         "needed, and the rest of the scene is not touched.", "polish")
        self.nav(back=("patch", "Patch"), nxt=("compare", "Compare"))

    def refresh(self):
        super().refresh()
        if self.win.job_step() == "polish":
            return
        if not self.prj.get("polish.enabled"):
            self.banner.show_msg("info", "Seam polish is off. The merged splat from the Patch step is the result.")
        elif self.status().state == "skipped":
            self.banner.show_msg("info", "<b>Nothing to polish.</b> " + self.status().detail)

    def show_results(self):
        o = self.prj.out("polish")
        r = core.load_json(o["json"])
        if not r:
            return
        b, a = r["seam_difference_before_255"], r["seam_difference_after_255"]
        t = [StatTile("Seam difference", f"{b:.1f} → {a:.1f}", "of 255, against the blended target, before → after",
                      "good" if a < b else "warn",
                      "How far the seam pixels are from a smooth blend of the two scans. Lower means the seam blends "
                      "better."),
             StatTile("Splats polished", f"{r['trained_splats']:,}", f"{r['dropped_transparent']:,} faded out and removed",
                      "neutral", "Splats within the seam band that were trained. All others are unchanged."),
             StatTile("Training", f"{r['steps']:,} steps", f"{r['views']} views · {r['seconds']:.0f} s", "neutral",
                      "Training steps and the number of camera views near the seams they learned from."),
             StatTile("Result", f"{r['total']:,}", "splats in polished.ply", "neutral")]
        self.results.addLayout(tiles_grid(t, 4))
        self.results.addWidget(Thumb(o["preview"], "One training view: before the polish, after it, and the target "
                                                   "(the base outside the area fading into the donor inside). The "
                                                   "outline marks the seam zone the training looked at.", max_h=300))
        row = QHBoxLayout()
        row.addWidget(label(f"Saved as {o['ply']}", "small"), 1)
        b3 = QPushButton(" Look in 3D")
        b3.setIcon(icon("view", "#334155", 13))
        b3.clicked.connect(lambda: self.win.go("view3d"))
        row.addWidget(b3)
        bf = QPushButton(" Show in folder")
        bf.setIcon(icon("folder", "#334155", 13))
        bf.clicked.connect(lambda: show_in_folder(o["ply"]))
        row.addWidget(bf)
        self.results.addLayout(row)


# ---- 7 Compare -----------------------------------------------------------------------------

class ComparePage(StepPage):
    run_text, group = "Render comparison", "compare"
    note = "Renders each viewpoint with the GPU. Takes about a minute."

    def __init__(self, win):
        super().__init__(win, "compare", "Check the result",
                         "Renders the same viewpoints from the base, the donor and the merged splat side by side, "
                         "so you can judge the seams before using the result.", "compare",
                         settings_title="What to render")
        self.nav(back=("polish", "Polish"), nxt=("view3d", "3D view"))

    def extra(self):
        self.vcard = Card("Viewpoints")
        self.vtext = label("", wrap=True)
        self.vtext.setTextFormat(Qt.TextFormat.RichText)
        self.vcard.add(self.vtext)
        b = QPushButton("Edit on the map")
        b.setObjectName("flat")
        b.clicked.connect(lambda: self.win.go("areas"))
        self.vcard.head.addWidget(b)
        self.body.addWidget(self.vcard)

    def refresh(self):
        super().refresh()
        n = len(self.prj.viewpoints)
        self.vtext.setText(f"{n} viewpoint{'s' * (n != 1)} drawn on the Areas map, top row first: "
                           + ", ".join(f"{i + 1} · {html.escape(v['name'])}" for i, v in enumerate(self.prj.viewpoints))
                           + ("<br/>Names in non-Latin letters show as <i>View 1</i>, <i>View 2</i>… in the "
                              "picture." if any(not v["name"].isascii() for v in self.prj.viewpoints) else "")
                           if n else
                           "No viewpoints yet. On the Areas page, pick the Viewpoint tool and drag from where the "
                           "camera stands toward what it should see, or click Suggest views.")

    def show_results(self):
        o = self.prj.out("compare")
        self.results.addWidget(Thumb(o["png"], "Rows are viewpoints, columns are the splats. Click to open full "
                                               "size and zoom in on the seams.", max_h=760))

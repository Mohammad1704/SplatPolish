"""Floors and rough position: known-answer checks for the alignment scripts and the Align page's tools.

Run:  .venv\\Scripts\\python.exe tests\\test_prealign.py [--quick]
      --quick skips the slower full alignments (about 4 minutes instead of 10).

From the base scan in tests/test_data.local.json it makes test scans with a known answer, in
%TEMP%\\scanmerge_tests\\prealign\\<a folder whose name has '&', '%', accents, Arabic and brackets>:
  * base_s7.ply: the base's floor 7 only (one floor);
  * donor_3floors.ply: three floors stacked, a fake one at the bottom (floor 8 moved down 8.3 m), floor 7
    in the middle and floor 8 on top; then made Y-up, turned 137 degrees and moved. The right answer is
    its middle floor, which the old 'lowest floor of the donor' rule could never pick;
  * base_s7_noceiling.ply: floor 7 with its ceiling cut away, so no floor-and-ceiling pair can be found.
Real projects and the user's settings are never touched.
"""
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_app as T  # noqa: E402
from test_app import BASE, SCRIPTS, TMP, check, core, results, script, section, wait_until  # noqa: E402

QUICK = "--quick" in sys.argv
D = TMP / "prealign" / "Floors & 50% (é) مسح [1]"
SYN_BASE = D / "base_s7.ply"
SYN_DONOR = D / "donor_3floors.ply"
NO_CEIL = D / "base_s7_noceiling.ply"
TRUTH = D / "truth.json"
TRUE_B_FLOOR = -6.47          # the donor's middle floor in its up frame (+y); its bottom floor is near -10.6
MAKE = r'''
import sys, json, numpy as np
sys.path.insert(0, P["scripts"])
import splat_io as sio
from align_splats import UP_OPTIONS
s = sio.load_ply(P["base"])
z = s["means"][:, 2]
rng = np.random.default_rng(5)
take = rng.random(len(z)) < 0.4
s7, s8 = (z > -4.75) & (z < -1.05), (z > -0.6) & (z < 3.1)
sio.save_ply(P["syn_base"], sio.subset(s, s7))
sio.save_ply(P["no_ceil"], sio.subset(s, s7 & (z < -2.2)))
parts = []
for m, dz in ((s8 & take, -8.3), (s7 & take, 0.0), (s8 & take, 0.0)):
    p = sio.subset(s, m)
    p["means"] = (p["means"] + np.array([0, 0, dz])).astype(np.float32)
    parts.append(p)
cat = {k: (np.concatenate([p[k] for p in parts]) if parts[0][k] is not None else None) for k in parts[0]}
cat["means"] = (cat["means"] + rng.normal(0, 0.003, cat["means"].shape)).astype(np.float32)
a = np.radians(137.0)
Rz = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
R = Rz @ UP_OPTIONS["+y"]
t = np.array([12.3, -4.5, 2.1])
sio.save_ply(P["syn_donor"], sio.transform(cat, R.T, -R.T @ t))      # p_base = R p_donor + t
json.dump({"R": R.tolist(), "t": t.tolist(), "n": int(len(cat["means"])), "yaw": 137.0, "tx": 12.3, "ty": -4.5},
          open(P["truth"], "w"))
print(json.dumps({"base": int(s7.sum()), "donor": int(len(cat["means"]))}))
'''
ERR = r'''
import sys, json, numpy as np
sys.path.insert(0, P["scripts"])
import splat_io as sio
a = json.load(open(P["a"], encoding="utf-8")); tr = json.load(open(P["truth"]))
Re, te, Rt, tt = (np.array(v) for v in (a["R"], a["t"], tr["R"], tr["t"]))
ang = float(np.degrees(np.arccos(np.clip((np.trace(Re.T @ Rt) - 1) / 2, -1, 1))))
p = sio.load_ply(P["donor"])["means"][::400].astype(np.float64)
e = np.linalg.norm(p @ Re.T + te - (p @ Rt.T + tt), axis=1)
print(json.dumps({"deg": ang, "max_mm": float(e.max() * 1000), "median_mm": float(np.median(e) * 1000)}))
'''
IMAGES = r'''
import cv2
from pathlib import Path
out = Path(P["out"])
m = json.load(open(out / "preview.json", encoding="utf-8"))
def img(name):
    return cv2.imdecode(np.fromfile(str(out / name), np.uint8), cv2.IMREAD_UNCHANGED) if (out / name).is_file() else None
bad, n = [], 0
for role, d in [("base", m["base"])] + [("donor " + u, v) for u, v in m["donor"]["ups"].items()]:
    s = img(d["side"]["png"]); n += 1
    if s is None or s.ndim != 3 or s.shape[2] != 4 or s.shape[:2] != (d["side"]["height"], d["side"]["width"]) or s[..., 3].max() == 0:
        bad.append(role + " side view")
    for name in d["plans"]:
        p = img(name); n += 1
        if p is None or p.ndim != 3 or p.shape[2] != 4 or p.shape[:2] != (d["frame"]["height"], d["frame"]["width"]) or p[..., 3].max() == 0:
            bad.append(role + " plan " + name)
print(json.dumps({"checked": n, "bad": bad}))
'''


def npy(code, **params):
    params = {k: str(v) for k, v in params.items()}
    return T.gpy(f"P = json.loads({json.dumps(json.dumps(params))})\n" + code, timeout=900)


def tail(r, n=500):
    return ((r.stdout or "") + (r.stderr or ""))[-n:]


def err_of(out_dir):
    a = out_dir / "alignment.json"
    if not a.is_file():
        return {"error": "no alignment.json"}
    return npy(ERR, scripts=SCRIPTS, a=a, truth=TRUTH, donor=SYN_DONOR)


def make_scans():
    section("Test scans with a known answer")
    D.mkdir(parents=True, exist_ok=True)
    if not all(p.is_file() for p in (SYN_BASE, SYN_DONOR, NO_CEIL, TRUTH)):
        r = npy(MAKE, scripts=SCRIPTS, base=BASE, syn_base=SYN_BASE, syn_donor=SYN_DONOR, no_ceil=NO_CEIL, truth=TRUTH)
        check("made a one-floor base and a three-floor, turned, Y-up donor", r.get("donor", 0) > 1_000_000, r)
    check("the test scans exist", all(p.is_file() for p in (SYN_BASE, SYN_DONOR, NO_CEIL, TRUTH)))


# ---- 1. the scripts ------------------------------------------------------------------------------

def scripts_checks():
    section("Preview: side views, floors and the first guess")
    out = D / "preview"
    shutil.rmtree(out, ignore_errors=True)
    t0 = time.time()
    r = script("align_preview.py", SYN_BASE, SYN_DONOR, out)
    check(f"the preview finishes ({time.time() - t0:.0f} s)", r.returncode == 0, tail(r))
    m = core.load_json(out / "preview.json") or {}
    g = m.get("guess") or {}
    base_lv = m.get("base", {}).get("levels", [])
    ups = m.get("donor", {}).get("ups", {})
    check("it finds the base's one floor", len(base_lv) == 1 and abs(base_lv[0]["floor"] + 4.38) < 0.06, base_lv)
    check("it shows the donor's up axis (+Y) and the same axis upside down (-Y)", set(ups) == {"+y", "-y"}, list(ups))
    lv = ups.get("+y", {}).get("levels", [])
    check("it finds the donor's three floors", len(lv) == 3, lv)
    flip = ups.get("-y", {}).get("levels", [])
    check("upside down, the floors' heights change sign and order",
          len(flip) == 3 and all(abs(a["floor"] + b["ceiling"]) < 0.06 for a, b in zip(flip, reversed(lv))), (lv, flip))
    check("the first guess picks the donor's MIDDLE floor (the old rule took the lowest)",
          g.get("b_up") == "+y" and g.get("b_level") == 1 and abs(g["b_band"][0] - TRUE_B_FLOOR) < 0.06, g)
    check("the first guess turns the donor to within 1 degree of the truth (137)",
          abs(((g.get("yaw", 0) - 137 + 180) % 360) - 180) < 1.0, g.get("yaw"))
    check("... and places it within 30 cm", math.hypot(g.get("tx", 0) - 12.3, g.get("ty", 0) + 4.5) < 0.3, g)
    check("every floor pair was tried and the right one scored clearly best",
          len(g.get("pairs_tried", [])) >= 3 and g.get("score", 0) > 1.2 * sorted(
              p["quick_score"] for p in g["pairs_tried"])[-2], g.get("pairs_tried"))
    r = npy(IMAGES, out=out)
    check("every side view and plan is a non-empty RGBA image of the size the file says",
          r.get("checked", 0) >= 10 and not r.get("bad"), r)

    section("Align finds the middle floor by itself")
    if not QUICK:
        o = D / "auto"
        t0 = time.time()
        r = script("align_splats.py", SYN_BASE, SYN_DONOR, o, "--restarts", "1")
        a = core.load_json(o / "alignment.json") or {}
        c = a.get("coarse", {})
        check(f"align finishes on the three-floor donor ({time.time() - t0:.0f} s)", r.returncode == 0, tail(r))
        check("it matched the donor's middle floor", abs((c.get("b_storey_floor_ceiling") or [0])[0] - TRUE_B_FLOOR) < 0.06, c)
        e = err_of(o)
        check("every donor point lands within 5 mm of where it belongs", e.get("max_mm", 99) < 5, e)
        check("only the matched floor is fitted, so the overlap is high", a.get("metrics", {}).get(
            "overlap_fraction_of_B", 0) > 0.5, a.get("metrics", {}).get("overlap_fraction_of_B"))

    section("Floors picked and position given by hand")
    o = D / "manual"
    r = script("align_splats.py", SYN_BASE, SYN_DONOR, o, "--restarts=1", "--b-up=+y", "--a-band=-4.38,-1.48",
               f"--b-band={TRUE_B_FLOOR},{TRUE_B_FLOOR + 2.9}", "--start=129,13.1,-5.3")
    a = core.load_json(o / "alignment.json") or {}
    c = a.get("coarse", {})
    check("align runs from a rough start (8 degrees and 1.1 m off)", r.returncode == 0, tail(r))
    check("it records that the floors were picked by hand and where it started",
          c.get("mode") == "rough position given" and c.get("floors_by_hand") == {"base": True, "donor": True}, c)
    e = err_of(o)
    check("... and still lands every donor point within 5 mm", e.get("max_mm", 99) < 5, e)
    if not QUICK:
        o = D / "manual_bottom"
        r = script("align_splats.py", SYN_BASE, SYN_DONOR, o, "--restarts=0", "--b-up=+y",
                   "--b-band=-10.62,-7.72", "--icp-schedule=0.5,0.25")
        a = core.load_json(o / "alignment.json") or {}
        check("forcing the wrong (bottom) floor does what it is told: that floor is matched",
              r.returncode == 0 and abs(a.get("coarse", {}).get("b_storey_floor_ceiling", [0])[0] + 10.62) < 0.06,
              (tail(r, 300), a.get("coarse")))
        check("... and its result is clearly worse than the right floor's",
              a.get("coarse", {}).get("match_score", 1) < 0.85, a.get("coarse", {}).get("match_score"))

    section("A base with no ceiling")
    o = D / "noceil_auto"
    r = script("align_splats.py", NO_CEIL, SYN_DONOR, o, "--restarts=0", "--b-up=+y")
    check("without a ceiling, automatic matching stops with a message that says what to do",
          r.returncode != 0 and "Floors and rough position" in tail(r), tail(r, 300))
    if not QUICK:
        o = D / "noceil_manual"
        r = script("align_splats.py", NO_CEIL, SYN_DONOR, o, "--restarts=0", "--b-up=+y", "--a-band=-4.38,-1.48",
                   f"--b-band={TRUE_B_FLOOR},{TRUE_B_FLOOR + 2.9}")
        e = err_of(o)
        check("with the floor heights given by hand it aligns to within 5 mm", r.returncode == 0 and e.get("max_mm", 99) < 5,
              (tail(r, 300), e))

    section("Matching areas")
    areas = D / "areas.json"
    # base: the west half of floor 7; donor: the same place in the donor's up frame
    json.dump({"base": [[[-40, -40], [3, -40], [3, 40], [-40, 40]]], "donor": []}, open(areas, "w"))
    o = D / "areas_base"
    r = script("align_splats.py", SYN_BASE, SYN_DONOR, o, "--restarts=0", "--b-up=+y", f"--areas={areas}",
               f"--b-band={TRUE_B_FLOOR},{TRUE_B_FLOOR + 2.9}", "--start=137,12.3,-4.5")
    a = core.load_json(o / "alignment.json") or {}
    check("align with a base area runs and records it", r.returncode == 0 and a.get("coarse", {}).get("areas") ==
          {"base": 1, "donor": 0}, (tail(r, 300), a.get("coarse", {}).get("areas")))
    check("... and the log says how much of the base was kept", "base surface points inside" in tail(r, 100000))
    e = err_of(o)
    check("... and lands within 5 mm", e.get("max_mm", 99) < 5, e)
    json.dump({"base": [], "donor": [[[0, 0], [1, 0]]]}, open(areas, "w"))
    r = script("align_splats.py", SYN_BASE, SYN_DONOR, D / "bad", "--b-up=+y", f"--areas={areas}")
    check("an area with two corners is refused with a clear message", r.returncode != 0 and "at least three" in tail(r), tail(r, 300))
    areas.write_text("not json", encoding="utf-8")
    r = script("align_splats.py", SYN_BASE, SYN_DONOR, D / "bad", "--b-up=+y", f"--areas={areas}")
    check("an unreadable areas file is refused with a clear message", r.returncode != 0 and "cannot read" in tail(r), tail(r, 300))
    json.dump({"base": [[[500, 500], [501, 500], [501, 501]]]}, open(areas, "w"))
    r = script("align_splats.py", SYN_BASE, SYN_DONOR, D / "bad", "--b-up=+y", f"--areas={areas}")
    check("an area with nothing inside is refused with a clear message", r.returncode != 0 and "larger base areas" in tail(r),
          tail(r, 300))

    section("Odd arguments")
    for args, want in ((["--b-band=-6,-3"], "--b-up as well"), (["--a-band=1,1.5"], "at least 1 m"),
                       (["--b-up=+y", "--start=abc"], "yaw_degrees,x,y"), (["--a-band=x"], "two heights"),
                       (["--b-up=+y", "--start=0,500,500"], "outside the base")):
        r = script("align_splats.py", SYN_BASE, SYN_DONOR, D / "bad", "--restarts=0", *args)
        check(f"align {' '.join(args)}: refused, saying '{want}'", r.returncode != 0 and want in tail(r), tail(r, 300))
    r = script("align_splats.py", SYN_BASE, SYN_DONOR, D / "bad", "--b-up", "-y", "--icp-schedule", "abc")
    check("old style '--b-up -y' is still the reason the app now writes '--b-up=-y'",
          r.returncode != 0 and "expected one argument" in tail(r), tail(r, 200))
    r = script("align_splats.py", SYN_BASE, SYN_DONOR, D / "bad", "--b-up=-y", "--icp-schedule=abc")
    check("'--b-up=-y' is read correctly (the run gets as far as the next setting)",
          r.returncode != 0 and "--icp-schedule needs" in tail(r), tail(r, 200))


# ---- 2. the app ------------------------------------------------------------------------------------

def app_checks():
    import test_deep
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest
    import prealign
    section("Floors and rough position in the app")
    proj = D / "app project"
    shutil.rmtree(proj, ignore_errors=True)
    proj.mkdir(parents=True)
    prj = core.Project()
    prj.data["folder"] = str(proj)
    prj.data["name"] = "floors test"
    prj.map("base")["splat"] = str(SYN_BASE)
    prj.map("donor")["splat"] = str(SYN_DONOR)
    prj.set("align.restarts", 1)
    prj.save()
    app, win = test_deep.window()
    errors = test_deep.Errors()
    with errors:
        win.open_project(proj / core.PROJECT_FILE)
        win.go("align")
        page = win.pages["align"]
        card = page.pre
        QTest.qWait(200)
        plain_sig = core.signature(win.prj, "align")
        check("the Align page has the 'Floors and rough position' card", card.isVisible())
        check("before the scans are shown, only the button is there", not card.body_w.isVisible()
              and card.show_btn.isEnabled() and "Show both scans" in card.show_btn.text())
        check("'Use my floors and position' is off and cannot be turned on yet", not card.use.isChecked()
              and not card.use.isEnabled())
        QTest.mouseClick(card.show_btn, Qt.MouseButton.LeftButton)
        busy = win.job_step() == "preview"
        check("the button runs the preview, and the sidebar shows Align as busy", busy and
              win.step_items["align"].sub.text() != "", win.step_items["align"].sub.text())
        seen_bar = wait_until(lambda: card.bar.isVisible() or not win.runner.busy(), 60)
        check("a progress bar shows while it runs", seen_bar)
        done = wait_until(lambda: not win.runner.busy(), 300)
        QTest.qWait(300)
        check("the preview finishes and the views appear", done and card.body_w.isVisible() and card.meta is not None,
              win.prj.data["runs"].get("preview"))
        check("the base side view shows 1 floor, the donor's 3", len(card.sides["base"].levels) == 1
              and len(card.sides["donor"].levels) == 3)
        check("the donor's list shows the first guess: level 2 (the middle)", card.combos["donor"].currentIndex() == 1,
              card.combos["donor"].currentText())
        check("the first guess is explained in words", "donor level 2 of 3 on base level 1 of 1" in card.guess_lbl.text(),
              card.guess_lbl.text())
        check("just looking changes nothing: Align still searches by itself", not win.prj.prealign["enabled"]
              and core.signature(win.prj, "align") == plain_sig and "--start" not in " ".join(core.make_job(win.prj, "align").args))

        # the overlay draws the donor where its pose says
        pose = card.st["pose"]
        q = (3.0, -2.0)
        sp = card.view.root.mapToScene(QPointF(q[0], -q[1]))
        bx, by = prealign.to_base(pose, q)
        check("the donor plan is drawn exactly where its turn and position put it",
              abs(sp.x() - bx) < 1e-6 and abs(-sp.y() - by) < 1e-6, (sp, bx, by))
        check("to_base and to_donor undo each other", all(abs(a - b) < 1e-9 for a, b in
                                                         zip(prealign.to_donor(pose, prealign.to_base(pose, q)), q)))

        # pick the donor's top floor by clicking its band in the side view
        sv = card.sides["donor"]
        top = sv.levels[2]
        u_mid = (sv.meta["u0"] + sv.meta["u1"]) / 2
        p = sv.mapFromScene(QPointF(u_mid, -(top["floor"] + top["ceiling"]) / 2))
        QTest.mouseClick(sv.viewport(), Qt.MouseButton.LeftButton, pos=p)
        QTest.qWait(100)
        pre = win.prj.prealign
        check("clicking a floor band picks that floor", pre["b_band"] == [top["floor"], top["ceiling"]], pre["b_band"])
        check("... turns 'use my floors and position' on", pre["enabled"] and card.use.isChecked())
        check("... and the list follows", card.combos["donor"].currentIndex() == 2)
        card.combos["donor"].setCurrentIndex(1)
        card.combo_picked("donor", 1)
        check("choosing a level in the list picks it too", win.prj.prealign["b_band"][0] == sv.levels[1]["floor"])
        # drag the floor line of the picked band: custom heights
        f0 = sv.band[0]
        y = sv.mapFromScene(QPointF(u_mid, -f0)).y()
        x = sv.viewport().width() // 2
        QTest.mousePress(sv.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(x, y))
        QTest.mouseMove(sv.viewport(), QPoint(x, y + 6))
        QTest.mouseRelease(sv.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(x, y + 6))
        nb = win.prj.prealign["b_band"]
        check("dragging the floor line gives custom heights", nb[0] < f0 - 0.01 and nb[1] == sv.levels[1]["ceiling"]
              and card.combos["donor"].currentText().startswith("Custom"), (f0, nb))
        card.combo_picked("donor", 1)

        # move the donor
        v = card.view
        v.fit()
        QTest.qWait(50)
        card.set_tool("move")
        before = dict(card.st["pose"])
        c = v.viewport().rect().center()
        p0, p1 = c + QPoint(-60, 0), c + QPoint(-20, 30)
        w0, w1 = v.mapToScene(p0), v.mapToScene(p1)
        QTest.mousePress(v.viewport(), Qt.MouseButton.LeftButton, pos=p0)
        QTest.mouseMove(v.viewport(), p1)
        QTest.mouseRelease(v.viewport(), Qt.MouseButton.LeftButton, pos=p1)
        after = win.prj.prealign["pose"]
        check("dragging moves the donor by exactly the distance dragged",
              abs(after["tx"] - before["tx"] - (w1.x() - w0.x())) < 1e-3
              and abs(after["ty"] - before["ty"] + (w1.y() - w0.y())) < 1e-3 and after["yaw"] == before["yaw"],
              (before, after))
        cq = v.donor_centre_q()
        cen = prealign.to_base(after, cq)
        card.turn_by(90)
        a2 = win.prj.prealign["pose"]
        cen2 = prealign.to_base(a2, cq)
        check("⟲ 90° turns it a quarter turn about its own centre", abs((a2["yaw"] - after["yaw"]) % 360 - 90) < 1e-6
              and math.dist(cen, cen2) < 1e-6, (after, a2))
        card.yaw.setValue(10.0)
        card.yaw_typed()
        check("typing a turn sets it", abs(win.prj.prealign["pose"]["yaw"] - 10.0) < 1e-6)
        # turn with Ctrl+drag about the centre
        k0 = win.prj.prealign["pose"]["yaw"]
        cs = v.mapFromScene(QPointF(cen2[0], -cen2[1]))
        a, b = cs + QPoint(80, 0), cs + QPoint(0, -80)          # a quarter turn counter-clockwise on screen
        QTest.mousePress(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, a)
        QTest.mouseMove(v.viewport(), b)
        QTest.mouseRelease(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, b)
        k1 = win.prj.prealign["pose"]["yaw"]
        check("Ctrl+drag turns the donor (a quarter turn on screen is 90 degrees)",
              abs(((k1 - k0) % 360) - 90) < 2.0, (k0, k1))

        # areas
        card.set_tool("base")
        p0, p1 = c + QPoint(-50, -40), c + QPoint(40, 50)
        w0, w1 = v.mapToScene(p0), v.mapToScene(p1)
        QTest.mousePress(v.viewport(), Qt.MouseButton.LeftButton, pos=p0)
        QTest.mouseMove(v.viewport(), p1)
        QTest.mouseRelease(v.viewport(), Qt.MouseButton.LeftButton, pos=p1)
        ba = win.prj.prealign["areas"]["base"]
        xs, ys = sorted([w0.x(), w1.x()]), sorted([-w0.y(), -w1.y()])
        check("a base area is stored as the rectangle drawn, in base metres", len(ba) == 1 and
              abs(min(p[0] for p in ba[0]) - xs[0]) < 0.01 and abs(max(p[1] for p in ba[0]) - ys[1]) < 0.01, ba)
        card.set_tool("donor")
        QTest.mousePress(v.viewport(), Qt.MouseButton.LeftButton, pos=p0)
        QTest.mouseMove(v.viewport(), p1)
        QTest.mouseRelease(v.viewport(), Qt.MouseButton.LeftButton, pos=p1)
        da = win.prj.prealign["areas"]["donor"]
        back = [prealign.to_base(win.prj.prealign["pose"], q) for q in (da[0] if da else [])]
        check("a donor area is stored in the donor's own frame, so it moves with the donor",
              len(da) == 1 and abs(min(b[0] for b in back) - xs[0]) < 0.01 and abs(max(b[1] for b in back) - ys[1]) < 0.01,
              (da, back))
        QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, pos=c + QPoint(5, 5))
        check("a click without dragging draws no area", len(win.prj.prealign["areas"]["donor"]) == 1)
        card.set_tool("erase")
        QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, pos=c + QPoint(5, 5))
        n_after = len(win.prj.prealign["areas"]["base"]) + len(win.prj.prealign["areas"]["donor"])
        check("Erase area removes the area clicked (the top one)", n_after == 1, win.prj.prealign["areas"])

        args = core.make_job(win.prj, "align").args
        check("Align now gets the floors, the start and the areas", all(T.arg_value(args, f) is not None for f in (
            "--a-band", "--b-band", "--start", "--areas")) and T.arg_value(args, "--b-up") == "+y", args[3:])
        job = core.make_job(win.prj, "align")
        check("... the areas file is written with the job", any(Path(k).name == "areas.json" for k in job.files))
        check("... and Align's signature changes with them", core.signature(win.prj, "align") != plain_sig)

        # upside down and back to the guess
        card.set_tool("donor")
        QTest.mousePress(v.viewport(), Qt.MouseButton.LeftButton, pos=p0)
        QTest.mouseMove(v.viewport(), p1)
        QTest.mouseRelease(v.viewport(), Qt.MouseButton.LeftButton, pos=p1)
        check("(a donor area is drawn again before turning it over)", len(win.prj.prealign["areas"]["donor"]) == 1)
        args = core.make_job(win.prj, "align").args
        check("the up axis is passed once, the one chosen on the card",
              [a for a in args if a.startswith("--b-up")] == ["--b-up=+y"], [a for a in args if a.startswith("--b-up")])
        cen_a = prealign.to_base(win.prj.prealign["pose"], v.donor_centre_q())
        band_a = list(win.prj.prealign["b_band"])
        QTest.mouseClick(card.flip, Qt.MouseButton.LeftButton)
        pre = win.prj.prealign
        cen_b = prealign.to_base(pre["pose"], v.donor_centre_q())
        check("Upside down switches the donor to -Y, with its heights turned over",
              pre["b_up"] == "-y" and abs(pre["b_band"][0] + band_a[1]) < 0.06, (pre["b_up"], band_a, pre["b_band"]))
        check("... keeps the donor's centre where it was", math.dist(cen_a, cen_b) < 1e-6, (cen_a, cen_b))
        check("... and removes the donor areas (they no longer fit) with a note",
              not pre["areas"]["donor"] and "areas were removed" in card.banner.text.text())
        QTest.mouseClick(card.reset_btn, Qt.MouseButton.LeftButton)
        pre = win.prj.prealign
        g = card.meta["guess"]
        check("'Back to the first guess' restores the guess and keeps the base area",
              pre["b_up"] == "+y" and pre["pose"]["yaw"] == g["yaw"] and len(pre["areas"]["base"]) == 1, pre)

        # turning it off
        QTest.mouseClick(card.use, Qt.MouseButton.LeftButton)
        check("switching 'use' off makes Align search by itself again (the choices are kept)",
              not win.prj.prealign["enabled"] and core.signature(win.prj, "align") == plain_sig
              and win.prj.prealign["pose"] is not None)
        QTest.mouseClick(card.use, Qt.MouseButton.LeftButton)
        check("... and on again uses them", win.prj.prealign["enabled"] and core.signature(win.prj, "align") != plain_sig)

        # saved and reopened
        win.save_now()
        saved = core.load_json(proj / core.PROJECT_FILE)["prealign"]
        check("the choices are saved in the project file", saved["enabled"] and saved["b_band"] == win.prj.prealign["b_band"])
        win.open_project(proj / core.PROJECT_FILE)
        win.go("align")
        QTest.qWait(200)
        check("reopening the project shows them again", card.body_w.isVisible() and
              card.st["b_band"] == win.prj.prealign["b_band"] and card.use.isChecked())
        shots = D / "shots"
        shots.mkdir(exist_ok=True)
        card.view.fit()
        page.findChild(__import__("PySide6.QtWidgets", fromlist=["QScrollArea"]).QScrollArea).ensureWidgetVisible(card.view)
        QTest.qWait(300)
        win.grab().save(str(shots / "align_floors.png"))

        if not QUICK:
            section("Align from the app with the choices")
            card.clear_areas()
            p = win.prj.prealign["pose"]
            win.prj.prealign["pose"] = {"yaw": p["yaw"] + 6, "tx": p["tx"] + 0.6, "ty": p["ty"] - 0.5}
            win.run("align")
            done = wait_until(lambda: not win.runner.busy(), 600)
            run = win.prj.data["runs"].get("align", {})
            check("Align runs with the floors and a rough position 6 degrees and 80 cm off", done and run.get("ok"), run)
            e = err_of(win.prj.out("align")["dir"])
            check("... and lands every donor point within 5 mm", e.get("max_mm", 99) < 5, e)
            txt = " ".join(w.text() for w in page.findChildren(__import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel))
            check("the results say which floors were matched and how", "Floors matched" in txt and
                  "floors picked by hand" in txt and "started from your rough position" in txt)
            check("Align is done", core.status(win.prj, "align").state == "done")
            card.turn_by(1)
            check("changing the position afterwards marks Align out of date", core.status(win.prj, "align").state == "outdated")

        section("Damaged choices in a project file")
        d = core.load_json(proj / core.PROJECT_FILE)
        for junk in ("text", [1, 2], {"enabled": True, "b_up": "sideways", "a_band": [3, 2], "b_band": ["a", 1],
                                      "pose": {"yaw": "x"}, "areas": {"base": [[[0, 0], [1]]], "donor": "no"}}):
            d["prealign"] = junk
            json.dump(d, open(proj / core.PROJECT_FILE, "w", encoding="utf-8"))
            ok = win.open_project(proj / core.PROJECT_FILE)
            win.go("align")
            QTest.qWait(100)
            pre = win.prj.prealign
            check(f"a project with prealign = {str(junk)[:40]} opens, and the junk is dropped",
                  ok and pre["b_up"] in ("", "+y") and pre["a_band"] is None and pre["b_band"] is None
                  and pre["areas"] == {"base": [], "donor": []} and pre["pose"] is None, pre)
        check("Align still makes a valid command after that", "--start" not in " ".join(core.make_job(win.prj, "align").args))
    check("no errors were raised inside the app", not errors.items, errors.items)
    win.close()


def main_():
    t0 = time.time()
    make_scans()
    if all(p.is_file() for p in (SYN_BASE, SYN_DONOR, TRUTH)):
        for name, fn in (("scripts", scripts_checks), ("app", app_checks)):
            try:
                fn()
            except Exception:  # noqa: BLE001
                import traceback
                check(f"section '{name}' ran to the end", False, traceback.format_exc()[-800:])
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed ({time.time() - t0:.0f} s)")
    for name, _, detail in failed:
        print(f"  FAILED: {name}\n          {detail[:300]}")
    return 1 if failed else 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main_())

"""Every setting the app shows, in one place.

Each entry says how the setting is edited, its default, whether it is a basic or an
advanced setting, the command-line flag it becomes, the hover text, and the help section
that explains it in more depth. The help section is found by the label: the matching help
page (docs/<page>.md) has a heading with exactly the same text.
"""
import re
from dataclasses import dataclass


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


HELP_PAGE = {"align": "align", "colour": "colour", "map": "areas", "areas": "areas", "patch": "patch",
             "polish": "polish", "compare": "compare", "env": "index", "maps": "maps", "view": "view3d"}


@dataclass
class Setting:
    key: str
    label: str
    kind: str                    # choice | bool | float | int | text
    default: object
    tip: str
    level: str = "basic"         # basic | advanced
    options: tuple = ()          # choice: ((value, label), ...)
    unit: str = ""
    lo: float = 0.0
    hi: float = 1.0
    step: float = 0.1
    decimals: int = 2
    cli: str = ""                # command-line flag; "" = used by the app itself
    todo: bool = False           # not built yet: shown disabled, linked to the to-do page

    @property
    def help(self):
        return f"{HELP_PAGE[self.key.split('.')[0]]}#{slug(self.label)}"

    @property
    def group(self):
        return self.key.split(".")[0]


SETTINGS = [
    # ---- 2 Align ------------------------------------------------------------------------
    Setting("align.b_up", "Donor's up axis", "choice", "auto",
            "Which axis points up in the donor file. Files made for web viewers are usually Y-up; "
            "XGRIDS and most training tools write Z-up. <i>Detect</i> tries each one, upside down too, and "
            "keeps the one whose walls match the base best.",
            options=(("auto", "Detect automatically"), ("+y", "+Y is up (web viewers)"),
                     ("-y", "-Y is up"), ("+z", "+Z is up (XGRIDS, COLMAP)"), ("-z", "-Z is up (upside down)")),
            cli="--b-up"),
    Setting("align.a_storey", "Base floor to match", "choice", "lowest",
            "If the base covers more than one floor, the donor is matched to a floor with the same "
            "floor-to-ceiling height. When several floors fit, this picks which one. Every floor of the "
            "donor is tried. To choose the floors yourself, use <i>Floors and rough position</i> below.",
            options=(("lowest", "Lowest floor that fits"), ("highest", "Highest floor that fits"),
                     ("best", "Best wall match")),
            cli="--a-storey"),
    Setting("align.min_opacity", "Surface opacity threshold", "float", 0.6,
            "Only splats more opaque than this count as real surfaces when the scans are matched. "
            "Raise it if the donor has many faint floaters; lower it for thin, sparse scans.",
            level="advanced", lo=0.05, hi=0.99, step=0.05, cli="--min-opacity"),
    Setting("align.max_scale", "Largest surface splat", "float", 0.06,
            "Only splats whose longest axis is shorter than this are used for matching. Big splats "
            "are blurry fill, and their centres do not sit on the surface.",
            level="advanced", unit="m", lo=0.005, hi=0.5, step=0.01, decimals=3, cli="--max-scale"),
    Setting("align.cell", "Wall map cell size", "float", 0.10,
            "The rough rotation search compares top-down maps of the walls, made of square cells "
            "this size. Larger cells are faster and more forgiving; smaller cells are more exact but "
            "can miss when the scans differ a lot.",
            level="advanced", unit="m", lo=0.02, hi=0.5, step=0.01, cli="--cell"),
    Setting("align.yaw_step", "Rotation search step", "float", 1.0,
            "The rough search tries every rotation around the vertical axis in steps of this many "
            "degrees, then searches ten times finer around the best one.",
            level="advanced", unit="°", lo=0.1, hi=10, step=0.5, decimals=1, cli="--yaw-step"),
    Setting("align.icp_schedule", "Fine-fit match distances", "text", "0.5, 0.25, 0.12, 0.06, 0.04, 0.03",
            "The fine fit (ICP) pairs each donor point with the nearest base surface closer than a "
            "distance, moves the donor to fit, and repeats with the next, smaller distance. Start "
            "large enough to cover the rough result's error and end near the scan noise. In metres, "
            "largest first.",
            level="advanced", unit="m", cli="--icp-schedule"),
    Setting("align.icp_iters", "Iterations per distance", "int", 8,
            "How many fit-and-repeat rounds run at each match distance. A round stops early once the "
            "donor stops moving.",
            level="advanced", lo=1, hi=50, step=1, cli="--icp-iters"),
    Setting("align.base_voxel", "Base sampling spacing", "float", 0.03,
            "Before the fine fit, the base's surfaces are thinned to one point per cube of this size. "
            "Smaller is more exact but slower.",
            level="advanced", unit="m", lo=0.005, hi=0.2, step=0.005, decimals=3, cli="--base-voxel"),
    Setting("align.donor_voxel", "Donor sampling spacing", "float", 0.05,
            "The same thinning for the donor's surfaces. The donor is the side that moves, so it can "
            "be a little coarser than the base.",
            level="advanced", unit="m", lo=0.005, hi=0.2, step=0.005, decimals=3, cli="--donor-voxel"),
    Setting("align.restarts", "Stability restarts", "int", 4,
            "Runs the fine fit again from slightly wrong starting points (up to 1° and 15 cm off). "
            "If they all land in the same place, the result can be trusted. 0 skips this check.",
            level="advanced", lo=0, hi=20, step=1, cli="--restarts"),
    Setting("align.offset_cell", "Local offset area size", "float", 2.0,
            "The quality map splits the floor into squares of this size and measures, in each, how "
            "far the donor would still need to move to fit the base. It shows where one scan is bent "
            "relative to the other.",
            level="advanced", unit="m", lo=0.5, hi=10, step=0.5, decimals=1, cli="--offset-cell"),

    # ---- 3 Colours ----------------------------------------------------------------------
    Setting("colour.enabled", "Match donor colours to base", "bool", True,
            "Corrects the donor's brightness and colour balance so patched areas do not look lighter "
            "or darker than the rest. It is measured on surfaces both scans see. Turn it off to keep "
            "the donor's own colours."),
    Setting("colour.pair_dist", "Pair distance", "float", 0.01,
            "A donor splat is compared with a base splat only if their centres are closer than this. "
            "Keeping it small makes sure both splats are on the same surface.",
            level="advanced", unit="m", lo=0.002, hi=0.1, step=0.002, decimals=3, cli="--pair-dist"),
    Setting("colour.normal_agree", "Orientation agreement", "float", 0.8,
            "Paired splats must face the same way: this is the smallest allowed cosine of the angle "
            "between them (1 = same direction). It stops a wall splat being compared with a floor "
            "splat in a corner.",
            level="advanced", lo=0.0, hi=1.0, step=0.05, cli="--normal-agree"),
    Setting("colour.min_opacity", "Surface opacity threshold", "float", 0.6,
            "Only splats more opaque than this are used to measure the colour difference.",
            level="advanced", lo=0.05, hi=0.99, step=0.05, cli="--min-opacity"),
    Setting("colour.max_scale", "Largest surface splat", "float", 0.06,
            "Only splats smaller than this are used to measure the colour difference; large splats "
            "blend several surfaces together.",
            level="advanced", unit="m", lo=0.005, hi=0.5, step=0.01, decimals=3, cli="--max-scale"),

    # ---- 4 Areas (map + new areas) --------------------------------------------------------
    Setting("map.px", "Map pixel size", "float", 0.03,
            "How much floor one pixel of the top-down map covers. Smaller shows more detail but "
            "takes longer and uses more memory.",
            level="advanced", unit="m", lo=0.01, hi=0.2, step=0.01, decimals=3, cli="--px"),
    Setting("map.min_opacity", "Map opacity threshold", "float", 0.3,
            "Splats more transparent than this are left out of the map, which hides faint floaters.",
            level="advanced", lo=0.0, hi=0.95, step=0.05, cli="--min-opacity"),
    Setting("map.ceiling_cut", "Ceiling cut", "float", 0.3,
            "Splats closer than this below the ceiling are left out of the map, so you look into the "
            "rooms from above without the ceiling in the way.",
            level="advanced", unit="m", lo=0.0, hi=1.5, step=0.05, cli="--ceiling-cut"),
    Setting("areas.margin_below", "Area starts below the floor", "float", 0.3,
            "New areas reach this far below the floor height, so the whole floor surface is "
            "included even where it is uneven or noisy.",
            level="advanced", unit="m", lo=0.0, hi=2.0, step=0.05),
    Setting("areas.margin_above", "Area ends above the ceiling", "float", 0.3,
            "New areas reach this far above the ceiling height, so the whole ceiling is included.",
            level="advanced", unit="m", lo=0.0, hi=2.0, step=0.05),

    # ---- 5 Patch ------------------------------------------------------------------------
    Setting("patch.local_refit", "Re-fit at each area", "bool", True,
            "Before cutting, the donor is fitted to the base again using only the surfaces in a ring "
            "just outside the area. The seam then matches even if one scan is slightly bent "
            "elsewhere. It adds a few seconds per area.",
            cli="--local-refit"),
    Setting("patch.output_name", "Output file name", "text", "merged",
            "Name of the merged splat. <i>.ply</i> is added, and it is saved in the project's "
            "<i>4_patch</i> folder."),
    Setting("patch.ring", "Re-fit ring width", "float", 1.5,
            "How far outside each area the re-fit looks for surfaces. A wider ring is more stable; "
            "a narrower one fits the seam itself more tightly.",
            level="advanced", unit="m", lo=0.3, hi=5.0, step=0.1, decimals=1, cli="--ring"),
    Setting("patch.seam_max_radius", "Large splats at the seam", "float", 0.3,
            "Splats bigger than this (2-sigma radius) that cross an area's edge are removed from "
            "both scans, so one scan's large blurry splats do not smear over the other.",
            level="advanced", unit="m", lo=0.02, hi=2.0, step=0.05, cli="--seam-max-radius"),
    Setting("patch.min_ring_surfaces", "Minimum ring surfaces", "int", 5000,
            "If the ring has fewer surface splats than this, the re-fit is skipped for that area "
            "and the global alignment is used. Too few surfaces give an unreliable fit.",
            level="advanced", lo=100, hi=1_000_000, step=500, cli="--min-ring-surfaces"),
    Setting("patch.min_donor_ratio", "Minimum donor coverage", "float", 0.1,
            "An area is skipped (the base is kept there) when the donor has fewer splats in it than this "
            "share of the base's. It stops an area the donor never scanned from becoming a hole.",
            level="advanced", lo=0.0, hi=1.0, step=0.05, cli="--min-donor-ratio"),

    # ---- 6 Polish -----------------------------------------------------------------------
    Setting("polish.enabled", "Polish the seams", "bool", True,
            "Runs a short training only on the splats near each seam, so the base and the donor blend instead of "
            "meeting at a hard edge. The rest of the scene is not changed. Turn it off to use the merged splat as it "
            "is."),
    Setting("polish.steps", "Training steps", "int", 1500,
            "How many training steps to run. More steps blend the seam more fully but take longer (about 25 "
            "steps per second on this GPU).",
            cli="--steps", lo=100, hi=20000, step=250),
    Setting("polish.band", "Seam band width", "float", 0.5,
            "Only splats closer than this to an area's edge are trained. Everything else stays exactly as it "
            "was.",
            level="advanced", unit="m", lo=0.1, hi=3.0, step=0.1, decimals=1, cli="--band"),
    Setting("polish.blend", "Blend width", "float", 0.4,
            "Across the seam, the target fades from the base to the donor over this distance, centred on the "
            "area's edge. Wider fades are softer but mix the two scans over a larger strip.",
            level="advanced", unit="m", lo=0.05, hi=2.0, step=0.05, cli="--blend"),
    Setting("polish.views", "Views per area", "int", 48,
            "How many virtual camera positions around each area are used for training, placed along the "
            "walking path where possible.",
            level="advanced", lo=8, hi=400, step=8, cli="--views"),
    Setting("polish.resolution", "Training image width", "int", 640,
            "Width of the training images in pixels. Larger images see finer detail but train more slowly.",
            level="advanced", unit="px", lo=256, hi=1920, step=64, cli="--width"),
    Setting("polish.lr_scale", "Learning rate scale", "float", 1.0,
            "Multiplies all learning rates. Lower it if the seam gets blotchy; raise it if it barely changes.",
            level="advanced", lo=0.1, hi=5.0, step=0.1, cli="--lr-scale"),

    # ---- 7 Compare ----------------------------------------------------------------------
    Setting("compare.base", "Show the base", "bool", True,
            "Render the base splat as it is now, for reference."),
    Setting("compare.donor", "Show the donor", "bool", True,
            "Render the aligned (and colour-matched) donor on its own."),
    Setting("compare.merged", "Show the merged result", "bool", True,
            "Render the merged splat exactly as it will look."),
    Setting("compare.tint", "Show patches tinted", "bool", True,
            "Render the merged splat again with the donor's splats tinted purple, so you can see "
            "exactly what was replaced."),
    Setting("compare.polished", "Show the polished result", "bool", True,
            "Render the seam-polished splat too, when the Polish step has made one."),
    Setting("compare.width", "Image width", "int", 960,
            "Width of each rendered view in pixels.",
            level="advanced", unit="px", lo=320, hi=3840, step=64),
    Setting("compare.height", "Image height", "int", 720,
            "Height of each rendered view in pixels.",
            level="advanced", unit="px", lo=240, hi=2160, step=48),
    Setting("compare.fov", "Field of view", "float", 90.0,
            "How wide the virtual camera sees, side to side. Wider shows more of the room but "
            "stretches the edges.",
            level="advanced", unit="°", lo=30, hi=140, step=5, decimals=0),
    Setting("compare.eye_height", "Camera height", "float", 1.6,
            "Height above the floor of new viewpoints you draw on the map.",
            level="advanced", unit="m", lo=0.2, hi=3.0, step=0.1, decimals=1),
    Setting("compare.target_height", "Look-at height", "float", 1.0,
            "Height above the floor of the point a new viewpoint looks at. Below the camera height, "
            "the view tilts down a little.",
            level="advanced", unit="m", lo=0.0, hi=3.0, step=0.1, decimals=1),

    # ---- 3D view --------------------------------------------------------------------------
    Setting("view.fov", "View angle", "float", 75.0,
            "How wide the 3D view sees, side to side. Wider shows more of the room; narrower looks more natural "
            "and shows detail larger.",
            level="advanced", unit="°", lo=30, hi=120, step=5, decimals=0),
    Setting("view.max_pixels", "Largest frame size", "float", 4.0,
            "Frames larger than this many million pixels are rendered smaller and stretched to fit. Lower it if "
            "moving around feels slow.",
            level="advanced", unit="MP", lo=0.3, hi=9.0, step=0.5, decimals=1),
    Setting("view.autostart", "Start automatically", "bool", True,
            "Start the 3D view (it uses the GPU) as soon as you open its page. Off: click Start.",
            level="advanced"),
]

SPEC = {s.key: s for s in SETTINGS}


def settings_for(group, level=None):
    return [s for s in SETTINGS if s.group == group and (level is None or s.level == level)]


# Inputs on the Maps page and the app preferences: not passed as flags, but they share the
# same hover text and help links.
FIELD_HELP = {
    "project_folder": ("Project folder", "maps",
                       "Where this project keeps its settings and every result: the aligned donor, maps, "
                       "the merged splat and previews. Pick an empty folder or an existing project's folder."),
    "project_name": ("Project name", "maps", "A short name for this merge, shown in the title bar."),
    "splat": ("Splat file", "maps",
              "The trained Gaussian splat of this scan: a <i>.ply</i> in the standard 3DGS layout or a "
              "<i>.splat</i> file. It is only read, never changed."),
    "folder": ("Scan folder", "maps",
               "The scanner's folder for this scan (raw or exported). The app looks inside for the "
               "splat, the walking path and the photos, and fills in what it finds."),
    "path": ("Walking path", "maps",
             "The scanner's trajectory, in the same frame as the splat (for XGRIDS: "
             "<i>project_data/poses.csv</i> in the raw folder). It is drawn on the area map so you "
             "can see where the operator walked."),
    "photos": ("Photos and poses", "maps",
               "The exported photo folder with <i>img_traj.csv</i>. Stored with the project for the "
               "timeline viewer and photo-level merge, which are not built yet."),
    "label": ("Display name", "maps", "How this scan is named in the app and on rendered previews."),
    "las": ("LiDAR map", "maps",
            "The scanner's own point cloud (<i>map.las</i> in the raw scan folder), in the same frame as its walking "
            "path. Lining it up with the base places this scan's walking path on the area map."),
    "env.python": ("Processing Python", "index",
                   "The Python that runs the processing scripts. It needs numpy, scipy and OpenCV; for Polish, "
                   "Compare and the 3D view also torch and gsplat."),
    "env.cuda": ("GPU launcher", "index",
                 "The script that starts that Python with the C++ and CUDA compilers ready, for gsplat (Polish, "
                 "Compare and the 3D view). ScanMerge's own <i>gpu_python.cmd</i> finds them by itself."),
    "pre.use": ("Use my floors and position", "align",
                "When on, Align matches the floors you picked, starts from where you placed the donor and uses "
                "only the areas you drew. When off, it finds everything by itself."),
    "pre.floors": ("Picking the floors", "align",
                   "Each scan seen from the side: its floors show as stacked bands. Click a band to match that "
                   "floor, or drag its floor and ceiling lines when no floor was found."),
    "pre.position": ("Lining up by hand", "align",
                     "Both scans from above, on top of each other: the base in teal, the donor in purple. Drag the "
                     "donor onto the base and turn it until the walls meet. Rough is enough: Align searches near it."),
    "pre.areas": ("Matching areas", "align",
                  "Rectangles that limit the matching to parts of each scan, for example the rooms both scans "
                  "cover. Donor areas move with the donor."),
    "pre.flip": ("Upside down", "align",
                 "Turns the donor over. Use it when the donor's plan looks like a mirror image of the base: no "
                 "turn can line up a mirror image."),
    "env.splatmend": ("Repair studio folder", "enhance",
                      "The SplatMend folder: the AI repair studio used by the <i>AI repair</i> step. It keeps its own "
                      "GPU environment, AI models and image-API key, and runs in the background while you use it."),
    "enhance.input": ("Repair this splat", "enhance",
                      "Which splat goes into the repair studio. Usually the newest enhanced version, else the patched "
                      "result. Your files are only read; every accepted repair is saved as a new version."),
}

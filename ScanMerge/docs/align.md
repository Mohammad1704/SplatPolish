# 2 · Align

The donor is moved and turned until it sits on the base. No control points are needed: the shared walls, floors and ceilings are enough indoors.

## How it works

1. **Surfaces.** Only opaque, small splats are used; they lie on real surfaces. Each splat's flattest axis gives the direction its surface faces.
2. **Up axis and floor.** For each possible up axis of the donor, the floor and ceiling heights are found from its horizontal surfaces. Every floor of the donor is tried against the chosen floor of the base, and the pair whose walls match best wins, so a donor that covers three floors is matched on the right one even when it is the middle one. You can also pick the floors yourself: see [Floors and rough position](#floors-and-rough-position).
3. **Rough rotation.** Both scans' walls are drawn as top-down maps. Every rotation is tried, and the one where the maps overlap best wins. The match score of the winner is compared with the best score at any clearly different angle.
4. **Fine fit (ICP).** Each donor point is paired with the nearest base surface, the donor is moved to bring the pairs together, and this repeats with smaller and smaller pairing distances. Far-off pairs count less, so clutter and changed objects do not pull the fit.
5. **Checks.** The fit is repeated from slightly wrong starts to check it is stable, and the remaining distances are measured.

## Reading the results

- **Surface distance** is the median gap between the two scans' surfaces where they overlap. It cannot get below the **noise floor**, the same measure between two halves of the base itself. A result within about half a centimetre of the noise floor is as good as the scans allow.
- **Local offset** shows, per area of the floor, how far the donor would still need to move. If one scan is slightly bent (for example from scanner drift on a long walk), some areas show a few centimetres. The patch's [local re-fit](patch.md#re-fit-at-each-area) corrects this at each seam.
- **Stability** is how far apart the restarts landed. Under 5 mm means the answer is reliable.
- **Rotation found** shows the match score of the winning angle against the best other angle. If they are close (less than 1.5 times apart), the building may look similar in several directions; check the wall overlay.
- **Wall overlay**: base walls in teal, donor walls in purple. Where the scans overlap, the colours should sit on top of each other.

## Floors and rough position

An optional card on the Align page for scans that Align cannot match by itself: when the scans cover different floors (one floor in the base, three in the donor), when a scan has no clear floor and ceiling, or when one scan is upside down or turned the wrong way. You show Align which floors belong together and where the donor roughly goes; Align then does the precise fit from there, searching only near your position.

1. Click **Show both scans**. Both scans are drawn from the side, with every floor the app found as a band, and from above, with the donor (purple) on top of the base (teal). It takes about half a minute and changes nothing.
2. The app makes a **first guess**: which floors match and how the donor is turned and placed. If the purple walls sit on the teal walls, the guess is right and you can simply run Align.
3. If not, pick the floors and drag the donor into place as below. Rough is enough: within a few degrees and a metre or so.

Your choices are saved in the project, and Align is marked out of date when you change them.

### Use my floors and position

When on, Align uses the floors, position and areas from this card instead of searching by itself. It switches on as soon as you change anything; switch it off to let Align search on its own again (your choices are kept for later).

### Picking the floors

Each side view shows one scan from the side, with the floors found as bands (Level 1 is the lowest). Click a band, or choose it in the list below the view, to pick that floor. The orange band is the floor in use: its solid line is the floor and its dashed line the ceiling.

If a scan has no clear floor and ceiling (for example a scan with the ceiling missing), its only band is the whole height. Drag the orange lines to where the floor and ceiling are; the list then shows **Custom heights**. Floor and ceiling must be at least 1 m apart.

The plan from above shows the walls of the picked floor of each scan, so picking a floor also changes what you line up.

### Lining up by hand

With **Move / turn donor** chosen, drag anywhere to move the donor. Drag the round handle at the end of the dashed line, or hold Ctrl and drag, to turn it about its centre (hold Shift as well to turn in steps of 15°). The **⟲ 90°** and **⟳ 90°** buttons turn it a quarter turn, and **Turn** sets the angle exactly. The wheel zooms and the right mouse button pans; **Fit** shows both plans whole.

Place it as well as you can by eye: Align searches within 15° and 2 m of your position, and the fine fit does the rest. **Back to the first guess** puts the floors and the donor back where the app first placed them.

### Matching areas

Rectangles that limit what is matched, for when only part of the scans overlap, or when one part has changed (furniture moved, a wall built). **Base area** draws on the base; only the base inside its areas is used. **Donor area** draws on the donor and moves with it; only the donor inside its areas is fitted. Draw around rooms both scans cover. **Erase area** removes the one you click, **Clear areas** removes them all.

Areas are only used while [Use my floors and position](#use-my-floors-and-position) is on. If an area holds too few surfaces to match, Align stops and says so: make it larger.

### Upside down

Turns the donor over (its up axis becomes the opposite one, such as −Y instead of +Y): its heights change sign, so the floor becomes the ceiling, and its plan is mirrored. Use it when the donor's side view shows the floor at the top. The donor keeps its centre and turn; its areas are removed because they no longer fit, so draw them again.

## Donor's up axis

Which axis points up in the donor file. XGRIDS and most training tools write +Z up. Files made for web viewers (such as `.splat`) are often +Y up. **Detect automatically** tries +Y, −Y, +Z and −Z (upside down) and keeps the one whose walls match best; choose one yourself only if detection picks the wrong one, or use [Upside down](#upside-down) below.

## Base floor to match

If the base covers more than one floor, this says which of its floors the donor is matched to: the **Lowest**, the **Highest**, or **Best wall match**, which tries every floor of the base against every floor of the donor and keeps the pair whose walls overlap best (slower). For example, a base that covers floors 7 and 8 with a donor of floor 7 needs **Lowest**. Every floor of the donor is always tried, so this only concerns the base. To pick a floor in the middle, or when the scans have no clear floor and ceiling, use [Floors and rough position](#floors-and-rough-position).

## Surface opacity threshold

Only splats more opaque than this count as surfaces (0 is invisible, 1 is solid). Raise it if a scan has many faint floaters; lower it for sparse scans where few splats are opaque. Default 0.6.

## Largest surface splat

Only splats whose longest axis is shorter than this are used. Large splats fill gaps and blur; their centres are not on the surface. Default 6 cm.

## Wall map cell size

The rough rotation search compares top-down wall maps made of square cells this size. Larger cells are faster and more forgiving of differences between the scans; smaller ones are more exact. Default 10 cm.

## Rotation search step

The rough search tries rotations in steps of this many degrees, then searches ten times finer around the best. One degree is enough because the fine fit corrects the rest. Default 1°.

## Fine-fit match distances

The list of pairing distances for the fine fit, largest first, in metres. The first must cover the rough result's error (usually within 20 to 30 cm). The last should be near the scan's noise (2 to 3 cm). More steps make the fit more robust but slower. Default `0.5, 0.25, 0.12, 0.06, 0.04, 0.03`.

## Iterations per distance

How many fit-and-repeat rounds run at each pairing distance. Each round stops early when the donor stops moving. Default 8.

## Base sampling spacing

Before the fine fit, the base's surface points are thinned to one per cube of this size. Smaller is more exact and slower. Default 3 cm.

## Donor sampling spacing

The same for the donor. The donor is the side that moves, so it can be coarser. Default 5 cm.

## Stability restarts

How many times the fine fit is repeated from a wrong start (up to 1° and 15 cm off) to check that it always lands in the same place. 0 skips the check and saves time. Default 4.

## Local offset area size

The size of the squares in the local offset map. Smaller squares show bending in more detail but are noisier, and squares with too few surfaces are left out. Default 2 m.

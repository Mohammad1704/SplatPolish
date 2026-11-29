# 2 · Align

The donor is moved and turned until it sits on the base. No control points are needed: the shared walls, floors and ceilings are enough indoors.

## How it works

1. **Surfaces.** Only opaque, small splats are used; they lie on real surfaces. Each splat's flattest axis gives the direction its surface faces.
2. **Up axis and floor.** For each possible up axis of the donor, the floor and ceiling heights are found from its horizontal surfaces, and matched to a floor of the base with the same height.
3. **Rough rotation.** Both scans' walls are drawn as top-down maps. Every rotation is tried, and the one where the maps overlap best wins. The match score of the winner is compared with the best score at any clearly different angle.
4. **Fine fit (ICP).** Each donor point is paired with the nearest base surface, the donor is moved to bring the pairs together, and this repeats with smaller and smaller pairing distances. Far-off pairs count less, so clutter and changed objects do not pull the fit.
5. **Checks.** The fit is repeated from slightly wrong starts to check it is stable, and the remaining distances are measured.

## Reading the results

- **Surface distance** is the median gap between the two scans' surfaces where they overlap. It cannot get below the **noise floor**, the same measure between two halves of the base itself. A result within about half a centimetre of the noise floor is as good as the scans allow.
- **Local offset** shows, per area of the floor, how far the donor would still need to move. If one scan is slightly bent (for example from scanner drift on a long walk), some areas show a few centimetres. The patch's [local re-fit](patch.md#re-fit-at-each-area) corrects this at each seam.
- **Stability** is how far apart the restarts landed. Under 5 mm means the answer is reliable.
- **Rotation found** shows the match score of the winning angle against the best other angle. If they are close (less than 1.5 times apart), the building may look similar in several directions; check the wall overlay.
- **Wall overlay**: base walls in teal, donor walls in purple. Where the scans overlap, the colours should sit on top of each other.

## Donor's up axis

Which axis points up in the donor file. XGRIDS and most training tools write +Z up. Files made for web viewers (such as `.splat`) are often +Y up. **Detect automatically** tries +Y, −Y and +Z and keeps the one whose walls match best; choose one yourself only if detection picks the wrong one.

## Base floor to match

If the base covers more than one floor, the donor is matched to a floor of the same floor-to-ceiling height. When several floors fit, this says which one: the lowest or the highest. For example, a base that covers floors 7 and 8 with a donor of floor 7 needs **Lowest**.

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

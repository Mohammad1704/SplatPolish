# 3D view

Fly through the scans in 3D and swipe between two of them. Use it before drawing areas to find what each scan shows better, and afterwards to check the merged and polished results.

The view runs on the GPU. The splats you choose are loaded once (about 2 seconds each) and then frames take around 15 milliseconds, so moving feels immediate. It starts by itself when you open the page; **Stop** frees the GPU memory.

## Left and right

**Left** is the splat shown on the left of the white swipe line, or on its own when **Right** is *None*. **Right** is the splat on the right of the line. Drag the line to move it.

You can show:

- **Base**: the scan you keep.
- **Donor (aligned)**: the donor after Align (and Colours), so it sits exactly on the base.
- **Merged**: the Patch result.
- **Merged, patches tinted**: the same, with the donor's splats tinted purple, so you can see what was replaced.
- **Seam-polished**: the Polish result.
- **Final (AI repair)**: the final result chosen on the [Result](result.md) page, when it is a version saved in AI repair. **Look in 3D** on that page opens it here with the base on the right.

A good way to look for problems: **Base** on the left, **Donor (aligned)** on the right, and sweep the line across a room. To check a seam: **Merged** on the left and **Seam-polished** on the right.

## Go to

Jumps to a viewpoint from the Areas map, to a view of an area from above, or to the start of the walking path. On the Areas page, double-clicking a viewpoint opens it here.

## Controls

| Do | To |
|---|---|
| Left-drag | Look around |
| Right-drag | Slide sideways and up or down |
| Mouse wheel | Step forward or back |
| W A S D or the arrow keys | Move (forward, left, back, right) |
| Q / E | Down / up |
| Shift (with a key) | Three times faster |
| Ctrl (with a key) | Slower |
| Drag the white line | Swipe between left and right |

Click the view once so it receives the keys. **Speed** sets how fast the keys move you. The bottom-left corner shows where you are, which way you face, and how long each frame takes.

## View angle

How wide the view is, side to side. 75° looks natural; wider angles show more of the room but stretch the edges. Default 75°.

## Largest frame size

Frames larger than this many million pixels are rendered smaller and stretched to fit the window. Lower it if moving feels slow on a very large screen. Default 4 MP.

## Start automatically

Start the GPU renderer as soon as the page opens. Turn it off to start it only when you click **Start**. Default on.

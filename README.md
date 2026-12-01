# GlassArchive

GlassArchive keeps the image evidence for a stained-glass panel in one local survey. Record which photograph was taken in transmitted or reflected light, whether it was made before or after treatment, and which original pixels were measured. Keep the camera file and its supplied support mask with the numerical result.

## Start

Run `./start.sh`, then open [the workbench](http://127.0.0.1:8425/). The compose project `glassarchive-205` binds to loopback, and the `panel-library` volume holds the survey data. Set `GLASSARCHIVE_WEB_PORT` to choose another host port. Run `docker compose stop` to stop the service and keep the volume. Docker can install the Python 3.11-locked dependencies from PyPI or use compatible wheels placed in `.wheelhouse/`.

For a local Python 3.11 environment, install `requirements.lock`, then run `GLASSARCHIVE_BIND=127.0.0.1 python -m glassarchive.web`. The default direct port is 8080. Set `GLASSARCHIVE_DATA` to give that instance a separate library directory.

## Examine a panel

1. Open the sample panel. **North aisle study · GA-01** contains five separately generated photographs of one synthetic study panel, with transmitted and reflected light before and after a simulated patch, including a second overlapping post-treatment reflected capture. The sample visibly identifies itself as synthetic.
2. Select **Before · transmitted**. Pick **Lead came distribution** or **Glass fragment register**, then use **Load exercise positions** and **Save finding**. The fragment list reports visible area, original bounding coordinates and unresolved edges.
3. Choose **Lead came section widths** and mark both ends of a visibly dark lead segment. Each station reads two flanks in the original detector grid. An uncertain edge leaves the width blank.
4. Choose **Paired panel coverage** to distinguish both, first only, second only and no measured support. **Two-light glass loss evidence** compares transmitted and reflected views and labels a shared opening cue separately from conflict and missing pixels.
5. For a treatment reading use **Before / after repair comparison** with two photos under the same illumination. The after training images move three pixels right and two up. Use the exercise positions to set that registration, or enter reference markers under **Additional parameters**.
6. Under **Vertical seam photo join**, combine two registered post-treatment reflected captures into one panel image with a single continuous vertical seam. Mark the allowed seam band, the painted cluster that must come from one capture (the seam is forced to one side of it) and the fine brush edges to protect. The workbench returns two candidates: a smoother seam and one that retains more of the cluster owner's original pixels, with the actual luminance step and retained detail for each. Every composite pixel is copied from one registered capture; positions with no measured evidence stay marked as missing. On a saved join, click the joined image to read the chosen capture and its native coordinates (a gap reads as missing evidence), and draw a short transect: a same-source segment yields one original-capture measurement line, while a crossing lists each capture's native range.
7. Under reflected light, **Painted detail ledger** records dark chromatic traces, lead and gaps separately. The photometry group compares colour and light in observed patches. The workbench also provides optical edge resolution, reference-scale checks, geometric profiles and scan registration.
8. Click the image to see the original pixel and save a spot reading. Select **Saved findings** to reopen an examination, reproduce it from the cited source, verify it or request another capture. Download its observed-pixel grid, a named CSV table or a finding image.
9. Select **Exchange** to download a PDF field sheet or a ZIP containing chosen findings, their report fingerprints and optionally the full original evidence. Verify the received archive and restore a separate survey when originals are present. Multiple source images can be imported from a separate capture ZIP after previewing its manifest.

## Input and reading limits

- Single-frame 8-bit PNG, TIFF, JPEG or WebP. Alpha below full opacity excludes a pixel. An optional monochrome support mask records additional unmeasured positions. The decoder applies EXIF orientation before checking dimensions. Per photograph and mask, the file budget is 18 MiB, each detector axis is 8–1024 pixels and the detector is at most 750,000 pixels.
- The exact supplied bytes are archived alongside the decoded photograph and support. Measurements use the decoded detector grid. Positions are zero-based pixel centres; physical dimensions use the capture's recorded millimetres per pixel. Wavelength response or paint chemistry cannot be inferred from RGB.
- The lead map is a dark, near-neutral optical cue. A glass fragment is a measured connected region in the selected frame. Unmeasured boundaries and inspection-frame truncation stay visible. Light-state reports describe observed image evidence, including exposure-related changes.
- A survey holds at most 36 photographs and 96 findings. Result bundles allow up to 24 findings within the pack size budget. Per-file and expanded limits apply to exchange and batch intake. Page output, raw tables and masks retain the finding's chosen coordinate frame.
- Registration can use translation, rigid or affine models with marked correspondences. Supported alignment needs sufficient shared measured samples. Inspect registered overlays and source coordinates before adopting a registration.

The workbench uses the local optical inspection and evidence infrastructure from the project's related in-house tools. Panel measurement, staged capture conditions, original file retention, the GA-01 example and the collection interface are implemented in this source root.

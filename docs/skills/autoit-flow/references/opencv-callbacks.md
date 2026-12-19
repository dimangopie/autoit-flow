# OpenCV / custom callback reference

Use this when built-in template matching or polling is not enough and you want
to write the vision computation yourself (for example with OpenCV). AutoIt
Flow owns registration, capture, validation, occurrence selection, coordinate
mapping and cleanup. Your callback owns the algorithm and returns data.

OpenCV is **not** a dependency of `autoit_flow`; install it in the project or
environment that uses the callback (`pip install opencv-python`).

## Registration API

```python
af.callbacks.register(kind, name, func, replace=False)
af.callbacks.unregister(kind, name)
af.callbacks.list(kind=None)

af.template.register_matcher("cv2_ncc", func)
af.template.unregister_matcher("cv2_ncc")
af.template.matchers()

af.watch.register_observer("cv2_state", func)
af.watch.unregister_observer("cv2_state")
af.watch.observers()
```

`kind` is `"template_matcher"` or `"watch_observer"`. Names are unique per
kind and per `Runtime`; registering a duplicate raises `USAGE_ERROR` unless
`replace=True`. Missing names raise `TARGET_NOT_FOUND`. Callbacks belong to
one `Runtime` instance and disappear with it.

## Template matcher callback

```python
af.template.match(
    "confirm-button",
    image=shot["path"],              # or omit image to capture live
    rect={"x": 800, "y": 400, "width": 900, "height": 500},
    origin={"x": shot["x"], "y": shot["y"]},
    threshold=0.82,
    scales=[0.9, 1.0, 1.1],
    occurrence=1,
    max_results=20,
    matcher="cv2_ncc",
    matcher_params={"method": "ccoeff"},
)
```

The callback receives one dict:

| Key | Meaning |
| --- | --- |
| `imagePath` | Path to the full source image (capture path or supplied image) |
| `templatePath` | Path to the template PNG |
| `imageSize`, `templateSize` | `{"width": int, "height": int}` |
| `searchRect` | Clamped search region in full-image pixels: `x,y,width,height` |
| `origin` | Screen origin of the source image, or `None` |
| `threshold`, `scales`, `nmsIou` | Options passed to `match()` |
| `occurrence`, `maxResults` | Result selection options |
| `matcher` | Registered matcher name |
| `params` | The `matcher_params` dict (default `{}`) |

Return **full-image pixel coordinates**, not coordinates relative to
`searchRect` and not screen coordinates:

```python
{
    "found": True,                 # optional; omitted means count >= occurrence
    "matches": [                   # ranked; occurrence selects this order
        {"x": 120, "y": 240, "width": 80, "height": 30, "score": 0.91},
    ],
    "scales": [1.0],               # optional metadata
}
```

A single top-level `x/y/width/height` (plus optional `score`) is also accepted
instead of `matches`. `found=False` or too few matches produces the normal
not-found result. AutoIt Flow validates finite numbers/sizes, adds
`bbox`, `centerX/centerY`, `count`, top-level `score/bbox/imageX/imageY`,
and — when `origin` is supplied — `screenX/screenY/screenBbox`. It also fills
null fields when not found. Extra keys on a match are preserved.

The callback must return a dict; exceptions, non-dict results, malformed
matches and non-positive sizes become `AfError(code="CALLBACK_ERROR")`.
Do the ROI crop, grouping, scoring and NMS inside the callback; use
`searchRect` only as a search limit.

## Watch observer callback

```python
af.watch.wait(
    "custom", observer="cv2_state",
    window={"title": "*Game*"},     # or rect=/monitor=/image=
    params={"threshold": 0.8},
    where=lambda value: value.get("found"),
    interval_ms=200, timeout_ms=5000,
)

for event in af.watch.iter("custom", observer="cv2_state", window=..., mode="change"):
    ...

handle = af.watch.start("custom", callback=on_event, observer="cv2_state", window=...)
```

`kind="custom"` captures a frame (full screen by default; pass `image=`,
`window=`, `selector=`, `rect=` or `monitor=` to narrow it) and calls the
registered observer with:

| Key | Meaning |
| --- | --- |
| `imagePath` | Captured image path |
| `screenOrigin` | `{"x","y"}` screen position of the image, or `None` |
| `params` | Caller-provided dict |
| `options` | Any extra non-capture options |
| `observer`, `runtime` | Registered name and the owning `Runtime` |

Return a JSON-friendly dict. `mode="change"` fingerprints the returned dict
(ignoring volatile keys such as `path`/`image`) and emits when it changes;
`mode="match"` emits when `where(value)` is truthy. If `where` is omitted,
the default checks `value["changed"]`, then `value["found"]`, then truthiness.
The callback runs on the watcher thread for `watch.start`; keep it
thread-safe and short, and inspect `handle.error` for exceptions. Every
callback failure is reported as `CALLBACK_ERROR`.

## Practical cv2 patterns

- Use `cv2.imread(ctx["imagePath"], cv2.IMREAD_GRAYSCALE)` and the same for
  `templatePath`; OpenCV reads BGR by default while PIL-based AutoIt Flow
  images are RGB, so always be explicit about color order if you load with
  Pillow instead.
- For solid-color or flat templates normalized correlation is undefined.
  Use masked matching, template variance checks or edge/gradient features,
  and give the template textured/anti-aliased content or a nontrivial mask.
- For icons that change appearance with scale, style or theme, try a small
  scale pyramid early and fall back to SIFT/ORB + RANSAC (with geometry
  checks) for textured images only.
- Prefer a unique crop, remove the click target from the template when the
  target is an anchor, and store several state variants instead of one
  brittle template. Validate with positive and negative examples.
- For visual game state, use a layered detector: cheap frame-difference or
  coarse color gate first, then template/OCR/detect confirmation on stable
  consecutive frames. Return structured scores and detections; let the
  caller decide the action. Keep heavy work out of selectors that run every
  poll tick and reuse compiled templates/cache where possible.
- Keep callbacks deterministic and testable as ordinary Python functions by
  passing paths/params in and returning plain dicts; unit-test algorithms on
  synthetic images and failure cases, then verify on a real screenshot.

## Generalizing same-type templates on first contact

When you meet a new UI or game and find several elements of the same class
(button style, card, list row, icon frame, selected/unselected state), collect
2–3 aligned crops per state first and analyze them with cv2 **before** deciding
what to save as a template:

1. **Find stable vs variable pixels.** Resize/crop samples to the same geometry
   and compute per-pixel variance or pairwise `cv2.absdiff`. Pixels that stay
   constant are candidates for the invariant template; pixels that change are
   labels, icons, hover/selection colors or animation.
2. **Reduce to structure.** For theme/color variants, use `cv2.Canny`/
   Sobel gradients or a grayscale edge template; for selection-state colors,
   keep the color/swatch as a separate `image.find` check rather than baking
   it into the template. A masked `cv2.matchTemplate` (mask = stable pixels)
   or a median composite template often matches every variant better than any
   single screenshot crop.
3. **Use shape/feature rules when icons change.** If the inner icon/text is
   the variable part, match the container frame/corners/size with contours and
   Hu moments, or use ORB/SIFT keypoints + `BFMatcher`/RANSAC homography with
   geometry checks for textured icons. Only match the whole icon when all
   class members share it.
4. **Encode it as one matcher.** Put the chosen cv2 logic in a registered
   `template_matcher` callback; return ranked `matches` in full-image pixels
   plus `score`, and let AutoIt Flow handle `origin`, `occurrence` and
   validation.
5. **Validate the generalization.** Run it on all collected positives and on
   at least one similar-looking negative; require all positives to pass and
   the negative to fail. Add scale/DPI checks if the target can resize. If no
   shared feature exists, keep the smallest set of explicit state variants
   instead of a per-screenshot template collection.

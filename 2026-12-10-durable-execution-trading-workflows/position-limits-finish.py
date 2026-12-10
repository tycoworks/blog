# Finishes a rendered timeline: trims blank bands to 24px, pads to 1568 wide, evens out the spacing
# inside the containers, and moves the arrows between the containers up to their mid-height.
import sys
from PIL import Image
import numpy as np
src, dst = sys.argv[1], sys.argv[2]

def runs_of(flags):
    out, start = [], None
    for y, f in enumerate(list(flags) + [False]):
        if f and start is None: start = y
        if not f and start is not None: out.append((start, y - 1)); start = None
    return out

a = np.asarray(Image.open(src).convert('RGB'))
keep = np.ones(a.shape[0], bool)
for s, e in runs_of(a.min(axis=(1, 2)) > 245):
    if e - s + 1 > 24: keep[s + 24:e + 1] = False
out = Image.fromarray(a[keep]); W = 1568
c = Image.new('RGB', (W, out.height), 'white'); c.paste(out, ((W - out.width) // 2, 0))
a = np.asarray(c).copy()

def channels(a): return a[..., 0].astype(int), a[..., 1].astype(int), a[..., 2].astype(int)
def containers(a):
    R, G, B = channels(a)
    yellow = (R > 235) & (G > 235) & (B < 232) & (B > 170)
    rows = np.where(yellow.sum(axis=1) > 200)[0]; top, bottom = rows.min(), rows.max()
    xs = np.where(yellow[top:bottom].sum(axis=0) > 20)[0]; spans = []; s0 = prev = xs[0]
    for x in xs[1:]:
        if x - prev > 20: spans.append((s0, prev)); s0 = x
        prev = x
    spans.append((s0, prev))
    return top, bottom, spans

# Even out the spacing inside the containers: title to figures, and figures to first trade, both
# become the gap between two trades.
top, bottom, spans = containers(a)
inside = np.zeros(a.shape[1], bool)
for l, r in spans: inside[l + 14:r - 14] = True
R, G, B = channels(a)
dark = ((np.maximum(np.maximum(R, G), B) < 110) & inside).sum(axis=1) > 3
purple = ((B > 190) & (R > 100) & (R < 190) & (G > 80) & (G < 150) & inside).sum(axis=1) > 40
boxes = [r for r in runs_of(purple) if top < r[0] < bottom]
# a trade box shows as two thin runs, its top and bottom edges: pair them up
edges = boxes
first_top = edges[0][0]
gap = edges[2][0] - edges[1][1] if len(edges) >= 3 else 30   # bottom edge of trade 1 to top edge of trade 2
text = [r for r in runs_of(dark) if top < r[0] and r[1] < first_top]
bands = [] if not text else [(text[0][1], text[1][0]), (text[-1][1], first_top)] if len(text) > 1 else [(text[0][1], first_top)]
cut = np.ones(a.shape[0], bool); add = []
for lo, hi in bands:
    extra = (hi - lo - 1) - gap
    if extra > 0:
        m = (lo + hi) // 2; cut[m - extra // 2:m - extra // 2 + extra] = False
    elif extra < 0:
        add.append(((lo + hi) // 2, -extra))
print('trade gap', gap, 'bands', [hi - lo - 1 for lo, hi in bands], 'rows cut', int((~cut).sum()))
index = [y for y in range(a.shape[0]) if cut[y]]
for m, n in add:
    at = index.index(m); index[at:at] = [m] * n
a = a[index].copy()

# Move the arrows up to the containers' mid-height
top, bottom, spans = containers(a); mid = (top + bottom) // 2
R, G, B = channels(a)
darkpx = (a.min(axis=2) < 235)  # anything that isn't white, between two containers, is the arrow
for (l0, r0), (l1, r1) in zip(spans, spans[1:]):
    gx0, gx1 = r0 + 6, l1 - 6
    ys, xs2 = np.where(darkpx[top:, gx0:gx1])
    if not len(ys): continue
    y0, y1, x0, x1 = ys.min() + top - 3, ys.max() + top + 3, xs2.min() + gx0 - 3, xs2.max() + gx0 + 3
    patch = a[y0:y1 + 1, x0:x1 + 1].copy(); a[y0:y1 + 1, gx0:gx1] = 255
    shift = (y0 + y1) // 2 - mid
    a[y0 - shift:y1 + 1 - shift, x0:x1 + 1] = patch
# Draw an arrow from each request, under its container, up to its dashed place inside
from PIL import ImageDraw
R, G, B = channels(a)
inside = np.zeros(a.shape[1], bool)
for l, r in spans: inside[l + 14:r - 14] = True
purple_px = (B > 190) & (R > 100) & (R < 190) & (G > 80) & (G < 150)
edge_rows = runs_of((purple_px & inside).sum(axis=1) > 40)
merged = []
for r in edge_rows:
    if merged and r[0] - merged[-1][1] <= 6: merged[-1] = (merged[-1][0], r[1])
    else: merged.append(r)
within = [r for r in merged if top < r[0] < bottom]
below = [r for r in merged if r[0] > bottom]
slots = [(within[i][0], within[i + 1][1]) for i in range(0, len(within) - 1, 2)]
img = Image.fromarray(a); draw = ImageDraw.Draw(img); ink = (147, 112, 219)  # the purple of the trade outlines
if below:
    request_top = below[0][0]
    for i, (l, r) in enumerate(spans):
        has_request = purple_px[below[0][0] - 2:below[0][1] + 3, l:r].sum() > 60
        if not has_request or i + 1 >= len(slots): continue
        x = (l + r) // 2; y_from = request_top - 6; y_to = slots[i + 1][1] + 8
        draw.line([(x, y_from), (x, y_to + 8)], fill=ink, width=2)
        draw.polygon([(x, y_to), (x - 5, y_to + 11), (x + 5, y_to + 11)], fill=ink)
# Redraw the title with its first words in bold, which Mermaid's own title can't do
from PIL import ImageFont
BOLD, REST = "AAPL trades", " (position limit $500,000, trade limit $100,000)"
b = np.asarray(img)
ink_rows = np.where((b[:top - 4].max(axis=2) < 120).sum(axis=1) > 0)[0]
if len(ink_rows):
    ty0, ty1 = ink_rows.min(), ink_rows.max()
    ink_cols = np.where((b[ty0:ty1 + 1].max(axis=2) < 120).sum(axis=0) > 0)[0]
    tx0, tx1 = ink_cols.min(), ink_cols.max()
    font_dir = "/System/Library/Fonts/Supplemental/"
    size = min(range(12, 48), key=lambda z: abs(ImageFont.truetype(font_dir + "Trebuchet MS.ttf", z).getlength(BOLD + REST) - (tx1 - tx0)))
    regular = ImageFont.truetype(font_dir + "Trebuchet MS.ttf", size); bold = ImageFont.truetype(font_dir + "Trebuchet MS Bold.ttf", size)
    draw.rectangle([tx0 - 6, ty0 - 6, tx1 + 6, ty1 + 6], fill="white")
    total = bold.getlength(BOLD) + regular.getlength(REST)
    x = (img.width - total) / 2; y = ty0 - regular.getbbox(BOLD + REST)[1]
    draw.text((x, y), BOLD, font=bold, fill=(51, 51, 51)); draw.text((x + bold.getlength(BOLD), y), REST, font=regular, fill=(51, 51, 51))
    print('title redrawn at size', size)
img.save(dst); print(Image.open(dst).size, 'containers', len(spans), 'slots', len(slots))

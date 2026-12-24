"""Shaded multi-view PNG of one or more STL files, no GPU or extra packages.

    python render.py out.png part.stl [part2.stl:#3a9d4a ...] [--title "Name"]

Each STL may carry a colour (":#rrggbb"); default colours cycle. Views: isometric (large),
front, right, top, all orthographic, with the overall size printed and a 10 mm scale bar.
Surfaces are point-splatted into a z-buffer (numpy only), so it handles million-triangle meshes.
"""

import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

PALETTE = ["#d9d9d9", "#3a9d4a", "#e07b39", "#4a7fd9", "#c94a6a", "#9a6ad9"]
BG = (34, 36, 40)


def read_stl(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:5] == b"solid" and b"facet" in data[:400]:
        v = [list(map(float, ln.split()[1:4])) for ln in data.decode(errors="ignore").splitlines()
             if ln.strip().startswith("vertex")]
        return np.array(v, dtype=np.float64).reshape(-1, 3, 3)
    n = int.from_bytes(data[80:84], "little")
    rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                        count=n, offset=84)
    return rec["v"].astype(np.float64)


def hex_rgb(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float64)


def view_matrix(name):
    """Rows: screen-right, screen-up, toward-viewer."""
    if name == "front":
        return np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)
    if name == "right":
        return np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], float)
    if name == "top":
        return np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
    az, el = np.radians(-35), np.radians(30)                     # isometric-ish from front-right, above
    fwd = np.array([np.sin(az) * np.cos(el), -np.cos(az) * np.cos(el), np.sin(el)])  # toward viewer
    right = np.cross([0, 0, 1], fwd); right /= np.linalg.norm(right)
    up = np.cross(fwd, right)
    return np.array([right, up, fwd])


def render(meshes, name, size, lo, hi):
    R = view_matrix(name)
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) @ R.T
    c0, c1 = corners.min(0), corners.max(0)
    scale = 0.9 * min(size[0] / max(c1[0] - c0[0], 1e-6), size[1] / max(c1[1] - c0[1], 1e-6))
    off = np.array([size[0] / 2 - scale * (c0[0] + c1[0]) / 2, size[1] / 2 + scale * (c0[1] + c1[1]) / 2])
    W, H = size
    zbuf = np.full(W * H, -np.inf); col = np.zeros((W * H, 3))
    light = R.T @ np.array([-0.35, 0.55, 0.76])
    rng = np.random.default_rng(0)
    for tris, rgb in meshes:
        n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        area = np.linalg.norm(n, axis=1); ok = area > 1e-12
        tris, n, area = tris[ok], n[ok] / area[ok, None], area[ok] / 2
        facing = n @ R[2]
        keep = facing > -0.05                                     # back faces are hidden anyway
        tris, n, area = tris[keep], n[keep], area[keep]
        shade = 0.30 + 0.70 * np.clip(n @ light, 0, 1) ** 0.9
        k = np.maximum(1, np.ceil(area * scale * scale * 6.0)).astype(int)   # samples per triangle
        for chunk in np.array_split(np.arange(len(tris)), max(1, int(k.sum() // 4_000_000) + 1)):
            kk = k[chunk]; idx = np.repeat(chunk, kk)
            r1, r2 = rng.random(len(idx)), rng.random(len(idx))
            s = np.sqrt(r1)
            p = (1 - s)[:, None] * tris[idx, 0] + (s * (1 - r2))[:, None] * tris[idx, 1] + (s * r2)[:, None] * tris[idx, 2]
            q = p @ R.T
            px = (q[:, 0] * scale + off[0]).astype(int); py = (off[1] - q[:, 1] * scale).astype(int)
            inside = (px >= 0) & (px < W) & (py >= 0) & (py < H)
            lin, depth, si = py[inside] * W + px[inside], q[inside, 2], idx[inside]
            order = np.lexsort((-depth, lin))                     # nearest first within each pixel
            lin, depth, si = lin[order], depth[order], si[order]
            first = np.ones(len(lin), bool); first[1:] = lin[1:] != lin[:-1]
            lin, depth, si = lin[first], depth[first], si[first]
            better = depth > zbuf[lin]
            zbuf[lin[better]] = depth[better]
            col[lin[better]] = rgb[None, :] * shade[si[better], None]
    zb, cb = zbuf.reshape(H, W), col.reshape(H, W, 3)
    for _ in range(4):                                            # fill small sampling gaps
        filled = np.isfinite(zb)
        pad_z = np.pad(zb, 1, constant_values=-np.inf); pad_c = np.pad(cb, ((1, 1), (1, 1), (0, 0)))
        nb = [(dy, dx) for dy in (0, 1, 2) for dx in (0, 1, 2) if (dy, dx) != (1, 1)]
        stack = np.stack([pad_z[dy:dy + H, dx:dx + W] for dy, dx in nb])
        cnt = np.isfinite(stack).sum(0)
        best = stack.argmax(0)
        gap = ~filled & (cnt >= 4)
        if not gap.any():
            break
        zb = zb.copy(); cb = cb.copy()
        for i, (dy, dx) in enumerate(nb):
            m = gap & (best == i)
            zb[m] = pad_z[dy:dy + H, dx:dx + W][m]; cb[m] = pad_c[dy:dy + H, dx:dx + W][m]
    zbuf = zb.ravel(); col = cb.reshape(-1, 3)
    img = np.where(np.isfinite(zbuf)[:, None], col, np.array(BG, float)).reshape(H, W, 3)
    # dark outline where depth jumps, for legibility
    z = np.where(np.isfinite(zbuf), zbuf, np.nan).reshape(H, W)
    jump = np.zeros((H, W), bool)
    dz = np.abs(np.diff(z, axis=1)); jump[:, 1:] |= ~(dz < 1.5) & ~(np.isnan(z[:, 1:]) & np.isnan(z[:, :-1]))
    dz = np.abs(np.diff(z, axis=0)); jump[1:, :] |= ~(dz < 1.5) & ~(np.isnan(z[1:, :]) & np.isnan(z[:-1, :]))
    img[jump] *= 0.35
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)), scale


def font(sz):
    for f in ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc"):
        try:
            return ImageFont.truetype(f, sz)
        except OSError:
            pass
    return ImageFont.load_default()


def main(argv):
    title = None
    if "--title" in argv:
        i = argv.index("--title"); title = argv[i + 1]; argv = argv[:i] + argv[i + 2:]
    out, specs = argv[0], argv[1:]
    meshes = []
    for i, spec in enumerate(specs):
        path, _, c = spec.partition(":#")
        meshes.append((read_stl(path), hex_rgb(c or PALETTE[i % len(PALETTE)])))
    allv = np.concatenate([m[0].reshape(-1, 3) for m in meshes])
    lo, hi = allv.min(0), allv.max(0); dims = hi - lo
    big, small = (1000, 760), (330, 250)
    sheet = Image.new("RGB", (big[0] + small[0] + 30, big[1] + 70), (22, 23, 26))
    d = ImageDraw.Draw(sheet)
    iso, sc = render(meshes, "iso", big, lo, hi)
    sheet.paste(iso, (10, 60))
    for j, v in enumerate(("front", "right", "top")):
        im, s = render(meshes, v, small, lo, hi)
        x, y = big[0] + 20, 60 + j * (small[1] + 5)
        sheet.paste(im, (x, y)); d.text((x + 8, y + 6), v, fill=(200, 200, 200), font=font(16))
        bar = 10 * s                                              # 10 mm scale bar in this ortho view
        d.line([(x + 10, y + small[1] - 12), (x + 10 + bar, y + small[1] - 12)], fill=(240, 200, 80), width=3)
        d.text((x + 14 + bar, y + small[1] - 22), "10 mm", fill=(240, 200, 80), font=font(13))
    tris = sum(len(m[0]) for m in meshes)
    d.text((14, 12), title or " + ".join(s.partition(":#")[0].split("/")[-1] for s in specs), fill=(240, 240, 240), font=font(24))
    d.text((14, 40), f"{dims[0]:.1f} x {dims[1]:.1f} x {dims[2]:.1f} mm   {tris:,} triangles", fill=(170, 170, 170), font=font(15))
    sheet.save(out)
    print(f"wrote {out}  {dims[0]:.1f} x {dims[1]:.1f} x {dims[2]:.1f} mm")


if __name__ == "__main__":
    main(sys.argv[1:])

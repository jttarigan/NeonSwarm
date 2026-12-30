"""Text-fitted boxes for the paper's diagrams (Figs. 1 and 2): every box is sized from its measured text plus a fixed
padding, so no box carries empty space. Coordinates are points (1/72 in) on an axes that fills the figure.

    d = Diagram(width_in, height_in)
    w, h = d.size(title, body)            # box size for that text
    d.box(x0, y0, title, body, ...)       # draw it with its lower-left corner at (x0, y0)
    d.save(pdf)                           # vector PDF + a 600 dpi PNG beside it (pdf2png, as the Excel figures)
"""
import os, subprocess
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

INK = "#333333"
PDF2PNG = os.path.join(os.environ.get("EXCEL_CHARTS", "excel_charts"), "pdf2png")   # charting helper, not released
plt.rcParams.update({"font.family": "sans-serif", "pdf.fonttype": 42})


class Diagram:
    def __init__(self, width_in, height_in, title_fs=6.8, body_fs=5.8, padx=6.0, pady=4.0, gap=2.6, spacing=1.25):
        self.fig = plt.figure(figsize=(width_in, height_in))
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.W, self.H = width_in * 72, height_in * 72
        self.ax.set_xlim(0, self.W); self.ax.set_ylim(0, self.H); self.ax.axis("off")
        self.tfs, self.bfs, self.padx, self.pady, self.gap, self.sp = title_fs, body_fs, padx, pady, gap, spacing
        self.r = self.fig.canvas.get_renderer()

    def measure(self, s, fs, weight="normal", spacing=None):
        """(width, height) in points of text s at fs, as matplotlib lays it out."""
        if not s:
            return 0.0, 0.0
        t = self.ax.text(0, 0, s, fontsize=fs, weight=weight, linespacing=spacing or self.sp)
        bb = t.get_window_extent(self.r)
        t.remove()
        k = 72 / self.fig.dpi
        return bb.width * k, bb.height * k

    def size(self, title, body="", title_fs=None, inner=None):
        """Box size for title + body (+ an inner box of size inner=(w, h) under the body)."""
        tw, th = self.measure(title, title_fs or self.tfs, "bold")
        bw, bh = self.measure(body, self.bfs)
        iw, ih = inner or (0, 0)
        w = max(tw, bw, iw) + 2 * self.padx
        h = 2 * self.pady + th + (self.gap + bh if body else 0) + (self.gap + ih if inner else 0)
        return w, h

    def box(self, x0, y0, title, body="", fc="#e6e6e4", tc=INK, w=None, h=None, title_fs=None, inner=None, edge=None):
        """Draw a box at (x0, y0); w/h default to the fitted size (pass w or h only to align boxes in a row).
        Text is centred; an inner box (its own size) is left for the caller to draw at the returned anchor."""
        fw, fh = self.size(title, body, title_fs, inner)
        w, h = w or fw, h or fh
        self.ax.add_patch(FancyBboxPatch((x0, y0), w, h, boxstyle="round,pad=0,rounding_size=4", facecolor=fc,
                                         edgecolor=edge or ("white" if tc == "white" else "#bbbbbb"), lw=0.8))
        cx = x0 + w / 2
        _, th = self.measure(title, title_fs or self.tfs, "bold")
        _, bh = self.measure(body, self.bfs)
        _, ih = inner or (0, 0)
        content = th + (self.gap + bh if body else 0) + (self.gap + ih if inner else 0)
        top = y0 + h - (h - content) / 2                       # content block centred vertically
        self.ax.text(cx, top, title, ha="center", va="top", fontsize=title_fs or self.tfs, color=tc, weight="bold")
        if body:
            self.ax.text(cx, top - th - self.gap, body, ha="center", va="top", fontsize=self.bfs, color=tc,
                         linespacing=self.sp, multialignment="center")
        inner_top = top - th - (self.gap + bh if body else 0) - self.gap
        return dict(x0=x0, y0=y0, x1=x0 + w, y1=y0 + h, cx=cx, cy=y0 + h / 2, inner_top=inner_top)

    def text(self, x, y, s, ha="center", va="center", color=INK, fs=None, **kw):
        self.ax.text(x, y, s, ha=ha, va=va, fontsize=fs or self.bfs, color=color, **kw)

    def arrow(self, p0, p1, style="-|>", ls="-"):
        self.ax.annotate("", p1, p0, arrowprops=dict(arrowstyle=style, lw=0.8, color=INK, shrinkA=0, shrinkB=0, ls=ls,
                                                     mutation_scale=7))

    def line(self, xs, ys, ls="-"):
        self.ax.plot(xs, ys, color=INK, lw=0.8, ls=ls, solid_capstyle="butt")

    def save(self, pdf):
        self.fig.savefig(pdf)
        png = pdf[:-4] + ".png"
        if not os.path.exists(PDF2PNG): return print("wrote", pdf, "(no PNG: set EXCEL_CHARTS to the charting helper)")
        subprocess.run([PDF2PNG, pdf, png, "600"], check=True, stdout=subprocess.DEVNULL)
        print("wrote", pdf, "+ 600 dpi PNG")

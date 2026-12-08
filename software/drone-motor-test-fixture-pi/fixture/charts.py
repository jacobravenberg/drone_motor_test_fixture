"""Dependency-free native charts with two Y axes and an arbitrary X metric."""
import math
import tkinter as tk
from tkinter import font as tkfont

BG, PANEL, TEXT, MUTED = "#eef2f5", "#ffffff", "#1b3040", "#576b79"
MINT, CORAL, GRID = "#087d61", "#b84c2d", "#dce5eb"
THEMES = {
    "Light": dict(bg=BG, panel=PANEL, text=TEXT, muted=MUTED, grid=GRID),
    "Dark": dict(bg="#101a24", panel="#172430", text="#edf4f5", muted="#a5b7c3", grid="#30424f"),
}
METRIC_INFO = {
    "thrust_n": ("Thrust", "N", "#18a882"),
    "current_a": ("Current", "A", "#e37c44"),
    "voltage_v": ("Voltage", "V", "#8e82df"),
    "temperature_c": ("Temperature", "C", "#ba9123"),
    "power_w": ("Power", "W", "#309bc9"),
    "efficiency_g_per_w": ("Thrust / power", "g/W", "#ab6bbd"),
    "output_pct": ("Applied PWM", "%", "#6886c8"),
}
AXES = {"Time": "t_s", **{info[0]:key for key,info in METRIC_INFO.items()}}

class CanvasScene:
    """Reuse canvas objects and fonts instead of rebuilding the display each frame."""
    def __init__(self, canvas):
        self.canvas = canvas
        self.items = {}
        self.counts = {}
        self.used = set()

    def begin(self):
        self.counts.clear()
        self.used.clear()

    def item(self, kind, coords, options):
        if kind == "line":
            options = {"width":1, "dash":()} | options
        elif kind == "text":
            options = {"anchor":"center"} | options
        index = self.counts.get(kind, 0)
        self.counts[kind] = index + 1
        key = kind, index
        self.used.add(key)
        previous = self.items.get(key)
        if previous is None:
            identifier = getattr(self.canvas, "create_" + kind)(*coords, **options)
        else:
            identifier, old_coords, old_options, visible = previous
            if coords != old_coords:
                self.canvas.coords(identifier, *coords)
            changes = {k:v for k,v in options.items() if old_options.get(k) != v}
            if not visible:
                changes["state"] = "normal"
            if changes:
                self.canvas.itemconfigure(identifier, **changes)
        self.items[key] = identifier, coords, options, True
        return identifier

    def create_text(self, *coords, **options):
        return self.item("text", coords, options)

    def create_line(self, *coords, **options):
        return self.item("line", coords, options)

    def create_oval(self, *coords, **options):
        return self.item("oval", coords, options)

    def finish(self):
        for key, (identifier, coords, options, visible) in self.items.items():
            if visible and key not in self.used:
                self.canvas.itemconfigure(identifier, state="hidden")
                self.items[key] = identifier, coords, options, False

class TrendChart(tk.Frame):
    def __init__(self, parent, metric="thrust_n", metric_info=None, **kwargs):
        super().__init__(parent, bg=PANEL, **kwargs)
        self.metric, self.xkey, self.rows = metric, "t_s", []
        self.metric_info = METRIC_INFO if metric_info is None else metric_info
        self.secondary, self.window, self.filtered, self.grid_lines = None, 60, True, True
        self.theme, self.probe = THEMES["Light"], None
        self.draw_after = None
        self.canvas = tk.Canvas(self, bg=PANEL, highlightthickness=0, height=180)
        self.canvas.pack(fill="both", expand=True)
        self.scene = CanvasScene(self.canvas)
        family = tkfont.nametofont("TkDefaultFont", root=self).actual("family")
        self.tick_font = tkfont.Font(root=self, family=family, size=9)
        self.title_font = tkfont.Font(root=self, family=family, size=10, weight="bold")
        self.empty_font = tkfont.Font(root=self, family=family, size=11)
        self.canvas.bind("<Configure>", lambda e:self.request_draw())
        self.canvas.bind("<Destroy>", self.cancel_draw)
        self.canvas.bind("<Button-1>", self.inspect)
        self.canvas.bind("<B1-Motion>", self.inspect)
        self.canvas.bind("<Double-Button-1>", self.clear_probe)

    def inspect(self, event):
        self.probe = max(0,min(1,(event.x-54)/max(1,self.canvas.winfo_width()-110)))
        self.request_draw()

    def clear_probe(self, _=None):
        self.probe = None
        self.request_draw()

    def cancel_draw(self,_=None):
        if self.draw_after is not None:
            self.canvas.after_cancel(self.draw_after)
            self.draw_after=None

    def request_draw(self):
        # Collapse a stream of touch/resize events into at most one pending redraw.
        if self.draw_after is None:
            self.draw_after=self.canvas.after(50,self.draw)

    def update_data(self, rows, metric=None, xkey="t_s", window=60, secondary=None, filtered=True, theme="Light", grid=True,redraw=True):
        self.rows, self.metric, self.xkey, self.window = rows, metric or self.metric, xkey, window
        self.secondary, self.filtered = secondary, filtered
        palette=THEMES[theme]
        if self.theme!=palette:
            self.canvas.configure(bg=palette["panel"])
            self.configure(bg=palette["panel"])
        self.theme, self.grid_lines = palette, grid
        if redraw:self.draw()

    def value(self, row, key):
        value = row.get("filtered_"+key) if self.filtered and "filtered_"+key in row else row.get(key)
        return value if isinstance(value,(int,float)) and math.isfinite(value) else None

    def draw(self):
        self.cancel_draw()
        if not self.winfo_ismapped():return
        c, theme = self.scene, self.theme
        w,h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w<150 or h<100: return
        keys = [self.metric]+([self.secondary] if self.secondary and self.secondary != self.metric else [])
        left,right,top,bottom = 55,w-58,32 if h<200 else 48,h-(55 if h<200 else 59)
        if bottom <= top: return
        c.begin()
        rows = [r for r in self.rows if self.value(r,self.xkey) is not None]
        if self.window and rows:
            end = rows[-1].get("t_s",0)
            rows = [r for r in rows if r.get("t_s",0)>=end-self.window]
        xs = [self.value(r,self.xkey) for r in rows]
        if not xs:
            c.create_text(w/2,h/2,text="Waiting for samples",fill=theme["muted"],font=self.empty_font)
            c.finish()
            return
        xmin,xmax = min(xs),max(xs)
        if xmax-xmin < 1e-9: xmax = xmin+1
        if self.xkey in ("t_s","run_s") and self.window:
            xmin,xmax=max(0,xmax-self.window),max(self.window,xmax)
        def px(x): return left+(x-xmin)/(xmax-xmin)*(right-left)
        for i in range(5):
            x = xmin+(xmax-xmin)*i/4
            c.create_text(px(x),bottom+13,text=f"{x:.1f}",fill=theme["muted"],font=self.tick_font)
        xname = "Time (s)" if self.xkey in ("t_s","run_s") else "%s (%s)" % self.metric_info[self.xkey][:2]
        c.create_text((left+right)/2,bottom+30,text=xname,fill=theme["muted"],font=self.tick_font)
        selected = rows[-1] if self.probe is None else min(rows,key=lambda r:abs(self.value(r,self.xkey)-(xmin+self.probe*(xmax-xmin))))
        if self.probe is not None:
            c.create_line(px(self.value(selected,self.xkey)),top,px(self.value(selected,self.xkey)),bottom,fill=theme["muted"],dash=(3,3))
        values_text = []
        for axis,key in enumerate(keys):
            name,unit,color=self.metric_info[key]
            ys=[self.value(r,key) for r in rows if self.value(r,key) is not None]
            c.create_text(left if axis==0 else right,19,text=f"{name} ({unit})",anchor="w" if axis==0 else "e",
                          fill=color,font=self.title_font)
            if not ys: continue
            ymin,ymax=min(0,min(ys)),max(ys)
            span=max(ymax-ymin,.1)
            ymin,ymax=ymin-span*.04,ymax+span*.1
            def py(y): return bottom-(y-ymin)/(ymax-ymin)*(bottom-top)
            ticks=3 if h<200 else 5
            for i in range(ticks):
                y=ymin+(ymax-ymin)*i/(ticks-1)
                yp=py(y)
                if axis==0 and self.grid_lines: c.create_line(left,yp,right,yp,fill=theme["grid"])
                c.create_text(left-6 if axis==0 else right+6,yp,text=f"{y:.3g}",anchor="e" if axis==0 else "w",
                              fill=color,font=self.tick_font)
            stride=max(1,math.ceil(len(rows)/600))
            points=rows[::stride]
            if points[-1] is not rows[-1]: points.append(rows[-1])
            segment=[]
            for row in points:
                value=self.value(row,key)
                if value is None:
                    if len(segment)>=4: c.create_line(*segment,fill=color,width=2,dash=(5,3) if axis else ())
                    segment=[]
                    continue
                x,y=px(self.value(row,self.xkey)),py(value)
                if self.xkey in ("t_s","run_s"): segment.extend((x,y))
                else: c.create_oval(x-2,y-2,x+2,y+2,fill=color,outline="")
            if len(segment)>=4: c.create_line(*segment,fill=color,width=2,dash=(5,3) if axis else ())
            value=self.value(selected,key)
            if value is not None:
                values_text.append(f"{name}: {value:.2f} {unit}")
                if self.probe is not None:
                    x,y=px(self.value(selected,self.xkey)),py(value)
                    c.create_oval(x-4,y-4,x+4,y+4,fill=color,outline="")
        stamp=selected.get("t_s",0) if self.window is not None else selected.get("run_s",selected.get("t_s",0))
        c.create_text(left,h-10,text="  |  ".join(values_text)+f"  @ {stamp:.2f} s",
                      fill=theme["text"],anchor="w",font=self.tick_font)
        c.finish()

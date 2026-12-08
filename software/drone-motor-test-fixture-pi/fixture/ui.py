"""Native Tk desktop UI. Layout here; motor control rules stay in controller.py."""
import copy
import json
import os
import re
import textwrap
import threading
import time
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox, font as tkfont
from uuid import uuid4
from .charts import TrendChart, METRIC_INFO, AXES, THEMES
from .filtering import validate_filter
from .library import RunLibrary, atomic_json
from .metadata import validate_metadata, identified, summary
from .presets import PresetStore
from .specimen_ui import SpecimenEditor
from .display_time import format_mst
from .touch import TouchInput, TapMenu, DragScale
from . import BUILD

class FixtureApp:
    def __init__(self, root, controller, project_dir, config_path, fullscreen=False):
        self.root, self.controller = root, controller
        self.project_dir, self.config_path = Path(project_dir), Path(config_path)
        self.config = controller.config
        self.library = RunLibrary(controller.run_dir)
        self.presets = PresetStore(Path(controller.run_dir)/"configurations.settings")
        expired = self.library.expire()
        self.client, self.token = uuid4().hex, None
        self.seq = self.since = 0
        self.rows, self.review_rows = [], []
        self.run_metadata, self.selected_run = [], None
        self.closed = self.busy = self.closing = False
        self.notice, self.notice_until = "", 0
        self.status = None
        self.last_completed = None
        self.compact = False
        self.job = self.job_result = None
        self.after_ids = set()
        self.last_heartbeat_at = time.monotonic()
        self.heartbeat_gap = self.heartbeat_max_gap = self.callback_max_time = 0.0
        self.slowest_callback = "None"
        self.next_chart_at = 0.0
        self.widget_values = {}
        self.preferences_path = Path(controller.run_dir)/"preferences.settings"
        try: prefs = json.loads(self.preferences_path.read_text(encoding="utf-8"))
        except (OSError,ValueError): prefs = {}
        try:self.specimen = validate_metadata(prefs.get("specimen", {}))
        except (ValueError,TypeError):self.specimen = validate_metadata({})
        self.theme = tk.StringVar(value=prefs.get("theme","Light") if prefs.get("theme") in THEMES else "Light")
        self.touch = tk.BooleanVar(value=bool(prefs.get("touch",True)))
        self.filtered = tk.BooleanVar(value=bool(prefs.get("filtered",True)))
        self.grid_lines = tk.BooleanVar(value=bool(prefs.get("grid",True)))
        self.chart_hz = tk.IntVar(value=prefs.get("chart_hz",2) if prefs.get("chart_hz",2) in (2,5) else 2)
        self.fullscreen = fullscreen
        root.title("Drone Motor Test Fixture - "+controller.mode.upper())
        icon_path=self.project_dir/"assets"/"motor-test-64.png"
        if icon_path.is_file():
            try:
                self.window_icon=tk.PhotoImage(file=str(icon_path))
                root.iconphoto(True,self.window_icon)
            except tk.TclError:
                pass  # An icon cannot prevent motor control or data recovery.
        root.tk.call("tk","scaling",1.25)
        self.font_family = tkfont.nametofont("TkDefaultFont").actual("family")
        self.ui_fonts = {}
        root.geometry(f"{min(1280,root.winfo_screenwidth()-40)}x{min(820,root.winfo_screenheight()-70)}")
        root.minsize(1000,600)
        root.attributes("-fullscreen",fullscreen)
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.bind("<Escape>",lambda e:self.stop())
        root.bind("<F11>",lambda e:self.toggle_fullscreen())
        root.bind("<Control-Shift-S>",lambda e:self.save_as())
        root.bind("<Control-o>",lambda e:self.open_bundle())
        root.bind("<Control-q>",lambda e:self.close())
        root.bind("<F1>",lambda e:self.show_help("USER_GUIDE.md"))
        root.bind("<Unmap>",self.on_unmap)
        root.report_callback_exception = self.callback_error
        self.build_menus()
        self.build()
        self.touch_input=TouchInput(root,self.stop_btn)
        self.tap_menu=TapMenu(self)
        self.slider_drag=DragScale(self.slider,lambda:self.token,self.slider_changed)
        self.apply_view()
        self.tap_menu.warm()
        self.refresh_runs()
        if expired: self.show_notice(f"Removed {len(expired)} expired, unidentified temporary run(s).")
        self.later(100,self.refresh)
        self.later(200,self.heartbeat)
        self.later(60000,self.expire_runs)

    def later(self, delay, callback):
        if self.closed: return
        def invoke():
            self.after_ids.discard(identifier)
            started=time.monotonic()
            try:callback()
            finally:
                elapsed=time.monotonic()-started
                if elapsed>self.callback_max_time:
                    self.callback_max_time,self.slowest_callback=elapsed,callback.__name__
                if elapsed>.25:
                    print(f"UI callback {callback.__name__} took {elapsed:.3f}s",file=sys.stderr,flush=True)
        identifier = self.root.after(delay,invoke)
        self.after_ids.add(identifier)

    def build_menus(self):
        # Keep menu actions in Tk, but render them as tap buttons inside the window.
        self.menu_bar = tk.Frame(self.root,bd=0,highlightthickness=0)
        self.menu_bar.pack(side="top",fill="x")
        self.menu = tk.Menu(self.root,tearoff=False)
        self.menus, self.menu_buttons = {}, {}
        self.all_menus = [self.menu]
        for name in ("File","Edit","View","Tools","Help"):
            button = ttk.Button(self.menu_bar,text=name,underline=0,style="MenuHeader.TButton",
                                command=lambda name=name:self.open_menu(name))
            menu = tk.Menu(button,tearoff=False)
            self.menus[name] = menu
            self.all_menus.append(menu)
            button.pack(side="left")
            self.menu_buttons[name] = button
            self.root.bind("<Alt-"+name[0].lower()+">",lambda event,name=name:self.open_menu(name))
        file = self.menus["File"]
        file.add_command(label="Open test archive...",command=self.open_bundle,accelerator="Ctrl+O")
        file.add_command(label="Save As... (all completed runs)",command=self.save_as,accelerator="Ctrl+Shift+S")
        file.add_command(label="Save selected runs as...",command=lambda:self.save_as(self.selected_ids()))
        file.add_separator()
        file.add_command(label="Export all completed runs to CSV...",command=self.export_csv)
        file.add_command(label="Export selected runs to CSV...",command=lambda:self.export_csv(self.selected_ids()))
        file.add_separator()
        file.add_command(label="Exit",command=self.close,accelerator="Ctrl+Q")
        edit=self.menus["Edit"]
        edit.add_command(label="Motor, propeller & test details...",command=self.edit_specimen)
        edit.add_command(label="Test settings & operating limits...",command=self.test_settings)
        edit.add_command(label="Digital filter...",command=self.filter_settings)
        view=self.menus["View"]
        themes=tk.Menu(view,tearoff=False)
        self.all_menus.append(themes)
        for name in THEMES: themes.add_radiobutton(label=name,variable=self.theme,value=name,command=self.apply_view)
        view.add_cascade(label="Appearance",menu=themes)
        chart_rates=tk.Menu(view,tearoff=False)
        self.all_menus.append(chart_rates)
        for rate in (2,5):
            chart_rates.add_radiobutton(label=f"{rate} updates/s"+(" (less CPU)" if rate==2 else ""),
                                       variable=self.chart_hz,value=rate,command=self.change_chart_rate)
        view.add_cascade(label="Chart refresh",menu=chart_rates)
        view.add_checkbutton(label="Larger touch controls",variable=self.touch,command=self.apply_view)
        view.add_checkbutton(label="Show filtered measurements",variable=self.filtered,command=self.change_chart_rate)
        view.add_checkbutton(label="Chart grid",variable=self.grid_lines,command=self.change_chart_rate)
        view.add_command(label="Full screen",command=self.toggle_fullscreen,accelerator="F11")
        view.add_separator()
        view.add_command(label="Reset chart selections",command=self.reset_charts)
        tools=self.menus["Tools"]
        tools.add_command(label="Tare load",command=lambda:self.action(self.controller.tare))
        tools.add_command(label="Run library",command=lambda:self.notebook.select(self.runs))
        tools.add_command(label="Refresh run library",command=self.refresh_runs)
        tools.add_command(label="Restore discarded runs...",command=self.restore_dialog)
        tools.add_command(label="Current configuration...",command=lambda:self.show_text("Current configuration",json.dumps(self.config,indent=2)))
        tools.add_command(label="Performance & input timing...",command=self.show_performance)
        helpmenu=self.menus["Help"]
        for title,name in (("Using the application","USER_GUIDE.md"), ("Raw sensor data","REAL_SENSORS.md"),
                           ("Motor & propeller field guide","FIELD_GUIDE.md")):
            helpmenu.add_command(label=title,command=lambda name=name:self.show_help(name))
        helpmenu.add_command(label="About",command=lambda:self.show_text("About",f"Drone Motor Test Fixture\nBuild {BUILD}\n\nNative Python / Tk desktop application.\nLocal operation and local files; no browser required."))
        self.root.bind("<F10>",lambda event:self.open_menu("File"))

    def open_menu(self,name):
        if not (self.closed or self.closing):self.tap_menu.open(name)
        return "break"

    def build(self):
        self.body=ttk.Frame(self.root,padding=(8,4))
        self.body.pack(fill="both",expand=True)
        self.stop_btn=ttk.Button(self.menu_bar,text="STOP MOTOR  ·  Esc",command=self.stop,style="Stop.TButton")
        self.stop_btn.pack(side="right",padx=(8,10),pady=4)
        self.status_area=ttk.Frame(self.menu_bar)
        self.status_area.pack(side="right",fill="x",expand=True,padx=(8,8),pady=2)
        self.badge=ttk.Label(self.status_area,text=self.controller.mode.upper(),style="Accent.TLabel",anchor="e")
        self.badge.pack(fill="x")
        self.status_detail="Starting acquisition..."
        self.status_line=tk.Label(self.status_area,text=self.status_detail,anchor="e",justify="right",
                                  height=2,wraplength=360,bd=0,highlightthickness=0)
        self.status_line.pack(fill="x")
        self.status_area.bind("<Configure>",lambda e:self.update_widget(self.status_line,wraplength=max(100,e.width-4)))
        self.notebook=ttk.Notebook(self.body)
        self.notebook.pack(fill="both",expand=True)
        self.live,self.runs=ttk.Frame(self.notebook,padding=5),ttk.Frame(self.notebook,padding=5)
        self.notebook.add(self.live,text="Live test")
        self.notebook.add(self.runs,text="Run library")
        self.notebook.bind("<<NotebookTabChanged>>",self.on_tab)
        # Use the unused space beside the tabs, leaving the chart rows untouched.
        self.setup_strip=ttk.Frame(self.notebook)
        self.setup_strip.place(relx=1,x=-5,y=0,anchor="ne")
        self.specimen_label=ttk.Label(self.setup_strip,font=self.ui_font(11))
        self.specimen_label.pack(side="left",padx=(0,10))
        self.specimen_btn=ttk.Button(self.setup_strip,text="Motor / prop details...",command=self.edit_specimen)
        self.specimen_btn.pack(side="right")
        self.update_specimen_summary()
        self.chart_selectors=[]
        self.build_live()
        self.build_runs()
        self.root.bind("<Configure>",self.on_resize,add="+")

    def chart_panel(self,parent,metric,secondary=None):
        frame=ttk.Frame(parent)
        frame.rowconfigure(1,weight=1)
        frame.columnconfigure(0,weight=1)
        options=ttk.Frame(frame)
        options.grid(row=0,column=0,sticky="ew",pady=(0,5))
        spec={"x":tk.StringVar(value="Time"),"y":tk.StringVar(value=METRIC_INFO[metric][0]),
              "y2":tk.StringVar(value=METRIC_INFO[secondary][0] if secondary else "None")}
        for label,key,values in (("X","x",list(AXES)),("Y","y",list(AXES)[1:]),("Y2","y2",["None"]+list(AXES)[1:])):
            ttk.Label(options,text=label,style="Axis.TLabel").pack(side="left",padx=(0,5))
            box=ttk.Combobox(options,textvariable=spec[key],values=values,width=12,state="readonly",style="Axis.TCombobox",height=8)
            self.chart_selectors.append(box)
            box.pack(side="left",fill="x",expand=True,padx=(0,5))
            box.bind("<<ComboboxSelected>>",lambda e:self.draw_charts())
        spec["chart"]=TrendChart(frame,metric)
        spec["chart"].grid(row=1,column=0,sticky="nsew")
        return frame,spec

    def build_live(self):
        self.live.columnconfigure(0,weight=1)
        self.live.rowconfigure(2,weight=1,minsize=200)
        metrics=self.metrics=ttk.Frame(self.live)
        self.metric_tiles=[]
        metrics.grid(row=1,column=0,sticky="ew",pady=(0,4))
        self.metric_labels={}
        self.metric_names={}
        for i,key in enumerate(METRIC_INFO):
            if key=="output_pct": continue
            metrics.columnconfigure(i,weight=1,uniform="metric")
            tile=ttk.Frame(metrics,style="Card.TFrame",padding=(6,4))
            tile.configure(height=self.ui_font(15,"bold").metrics("linespace")+8)
            tile.pack_propagate(False)
            self.metric_tiles.append(tile)
            tile.grid(row=0,column=i,sticky="nsew",padx=(0,5))
            name,unit,_=METRIC_INFO[key]
            self.metric_names[key]=ttk.Label(tile,text=name,style="Card.TLabel")
            self.metric_names[key].pack(anchor="w")
            value=ttk.Label(tile,text="-- "+unit,style="Value.TLabel")
            value.pack(anchor="w")
            self.metric_labels[key]=value
        charts=ttk.Frame(self.live)
        charts.grid(row=2,column=0,sticky="nsew")
        charts.columnconfigure(0,weight=1,uniform="chart")
        charts.columnconfigure(1,weight=1,uniform="chart")
        charts.rowconfigure(0,weight=1)
        a,self.plot_a=self.chart_panel(charts,"thrust_n")
        b,self.plot_b=self.chart_panel(charts,"power_w","current_a")
        a.grid(row=0,column=0,sticky="nsew",padx=(0,8))
        b.grid(row=0,column=1,sticky="nsew")
        self.chart_a,self.chart_b=self.plot_a["chart"],self.plot_b["chart"]
        self.raw_text=ttk.Label(self.live,text="60-second display · Tap a chart to inspect · Double-tap to release",style="Hint.TLabel")
        self.raw_text.grid(row=3,column=0,sticky="ew",pady=(3,2))
        ramp=self.ramp_frame=ttk.LabelFrame(self.live,text="Ramp test",padding=(8,4),style="Ramp.TLabelframe")
        ramp.grid(row=4,column=0,sticky="ew",pady=(0,4))
        test=self.config.get("test",{})
        self.run_label=tk.StringVar(value=f"Test {len(self.library.list())+1}")
        self.ramp_target=tk.StringVar(value=str(test.get("target_pct",20)))
        self.ramp_rate=tk.StringVar(value=str(test.get("ramp_rate_pct_s",5)))
        self.ramp_hold=tk.StringVar(value=str(test.get("hold_seconds",5)))
        self.ramp_entries = []
        for i,(title,var,width) in enumerate((("Run",self.run_label,10),("Target %",self.ramp_target,5),
                                             ("Rate %/s",self.ramp_rate,5),("Hold s",self.ramp_hold,5))):
            column=i*2
            ttk.Label(ramp,text=title,style="Ramp.TLabel").grid(row=0,column=column,sticky="w",padx=(0,5))
            ramp.columnconfigure(column+1,weight=2 if i==0 else 1)
            entry=ttk.Entry(ramp,textvariable=var,width=width,style="Ramp.TEntry")
            entry.grid(row=0,column=column+1,sticky="ew",padx=(0,12))
            self.ramp_entries.append(entry)
        self.ramp_btn=ttk.Button(ramp,text="START RAMP",command=lambda:self.prepare_run(True),style="Ramp.TButton")
        self.ramp_btn.grid(row=0,column=8,sticky="e")
        manual=self.manual_frame=ttk.Frame(self.live,padding=(6,3))
        manual.grid(row=5,column=0,sticky="ew")
        top=ttk.Frame(manual)
        top.pack(fill="x")
        self.applied_text=ttk.Label(top,text="Applied 0.0% / PWM off")
        self.applied_text.pack(side="left")
        self.tare_btn=ttk.Button(top,text="Tare",command=lambda:self.action(self.controller.tare))
        self.tare_btn.pack(side="right",padx=(8,0))
        self.arm_btn=ttk.Button(top,text="ARM MANUAL",command=lambda:self.prepare_run(False))
        self.arm_btn.pack(side="right",padx=(8,0))
        self.zero_btn=ttk.Button(top,text="ZERO",command=self.zero)
        self.zero_btn.pack(side="right",padx=(8,0))
        bottom=ttk.Frame(manual)
        bottom.pack(fill="x",pady=(4,0))
        self.slider_value=tk.DoubleVar(value=0.0)
        self.slider=tk.Scale(bottom,variable=self.slider_value,from_=0,to=self.config["limits"]["max_throttle_pct"],
                             resolution=.1,orient="horizontal",showvalue=False,
                             width=36,sliderlength=56,highlightthickness=0,bd=1,sliderrelief="raised",
                             command=self.slider_changed,state="disabled")
        self.slider.pack(side="left",fill="x",expand=True,padx=(0,12))
        self.manual_value=tk.StringVar(value="0.0")
        self.manual_entry=ttk.Entry(bottom,textvariable=self.manual_value,width=6,style="Control.TEntry")
        self.manual_entry.pack(side="left")
        self.manual_entry.bind("<Return>",lambda e:self.apply_manual())
        self.apply_btn=ttk.Button(bottom,text="Set %",command=self.apply_manual,style="Control.TButton")
        self.apply_btn.pack(side="left",padx=(8,0))

    def build_runs(self):
        self.runs.columnconfigure(0,weight=1)
        self.runs.rowconfigure(3,weight=1,minsize=200)
        toolbar=ttk.Frame(self.runs)
        toolbar.grid(row=0,column=0,sticky="ew",pady=(0,8))
        for text,command in (("Refresh",self.refresh_runs),("Save selected...",lambda:self.save_as(self.selected_ids())),
                             ("Export CSV...",lambda:self.export_csv(self.selected_ids())),
                             ("Edit details...",self.edit_selected),("Discard selected",self.discard_selected)):
            ttk.Button(toolbar,text=text,command=command).pack(side="left",padx=(0,7))
        listing=ttk.Frame(self.runs)
        listing.grid(row=1,column=0,sticky="ew")
        self.run_list=ttk.Treeview(listing,columns=("name","mode","motor","status"),show="headings",
                                   selectmode="extended",height=5)
        for key,text,width in (("name","Run / date (MST)",280),("mode","Mode",75),("motor","Motor / propeller",330),("status","Retention",235)):
            self.run_list.heading(key,text=text)
            self.run_list.column(key,width=width,minwidth=60)
        scroll=ttk.Scrollbar(listing,orient="vertical",command=self.run_list.yview)
        self.run_list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        self.run_list.pack(fill="x",expand=True)
        self.run_list.bind("<<TreeviewSelect>>",self.select_run)
        self.review_details=ttk.Label(self.runs,text="Select a run to review. Ctrl/Shift selects multiple runs for saving or export.",wraplength=1100)
        self.review_details.grid(row=2,column=0,sticky="ew",pady=8)
        panel,self.review_plot=self.chart_panel(self.runs,"power_w","current_a")
        panel.grid(row=3,column=0,sticky="nsew")
        self.review_chart=self.review_plot["chart"]
        self.retention_label=ttk.Label(self.runs,text="Unidentified, unsaved runs expire after 3 days. Saved and identified runs remain. Restore discarded runs in Tools.",style="Hint.TLabel",wraplength=950)
        self.retention_label.grid(row=4,column=0,sticky="ew",pady=(6,0))

    def save_preferences(self):
        atomic_json(self.preferences_path,dict(theme=self.theme.get(),touch=self.touch.get(),
                    filtered=self.filtered.get(),grid=self.grid_lines.get(),chart_hz=self.chart_hz.get(),specimen=self.specimen))

    def change_chart_rate(self):
        self.save_preferences()
        self.draw_charts()

    def show_performance(self):
        self.show_text("Performance & input timing",
            f"Build: {BUILD}\nApplication folder: {self.project_dir.resolve()}\n\n"
            f"Slider input: {self.touch_input.windows_touch.status(self.slider)}\n\n"
            f"Acquisition: {self.config['sample_hz']:g} samples/s per analog channel\n"
            f"Chart refresh: up to {self.chart_hz.get()} updates/s\n"
            f"Latest interface heartbeat interval: {self.heartbeat_gap:.3f} s\n"
            f"Longest heartbeat interval since arming: {self.heartbeat_max_gap:.3f} s\n"
            f"Heartbeat stop threshold: {self.config['limits']['ui_timeout_seconds']:g} s\n"
            f"Slowest scheduled UI callback since arming: {self.slowest_callback}, {self.callback_max_time:.3f} s\n\n"
            "Heartbeat intervals should normally be about 0.2 s. A long interval means the interface was delayed.\n\n"
            "View > Chart refresh changes display work only. Acquisition, raw protective limits and recorded samples keep their configured rate.\n\n"
            "Long callbacks and heartbeat delays are printed to the terminal, or to runs/launcher.log when started from the Pi desktop icon. These measurements do not establish physical touchscreen latency.")

    def ui_font(self, size, weight="normal"):
        key = size, weight
        if key not in self.ui_fonts:
            self.ui_fonts[key] = tkfont.Font(root=self.root, family=self.font_family, size=size, weight=weight)
        return self.ui_fonts[key]

    def update_widget(self, widget, **options):
        """Avoid invalidating Tk layout/paint for unchanged readouts."""
        previous = self.widget_values.setdefault(widget, {})
        changed = {key:value for key,value in options.items() if previous.get(key) != value}
        if changed:
            widget.configure(**changed)
            previous.update(changed)

    def apply_view(self):
        self.widget_values.clear()
        palette=THEMES[self.theme.get()]
        size=13 if self.touch.get() else 11
        menu_size=16 if self.touch.get() else 14
        value_size=15 if self.touch.get() else 14
        menu_font=self.ui_font(menu_size)
        self.menu_bar.configure(bg=palette["bg"])
        self.status_line.configure(bg=palette["bg"],fg=palette["text"],font=self.ui_font(11))
        for menu in self.all_menus:
            menu.configure(font=menu_font,bg=palette["panel"],fg=palette["text"],
                           activebackground="#226b85",activeforeground="#ffffff")
        self.manual_entry.configure(font=self.ui_font(value_size))
        for entry in self.ramp_entries:
            entry.configure(font=self.ui_font(14 if self.touch.get() else 13))
        for box in self.chart_selectors:
            box.configure(font=self.ui_font(13 if self.touch.get() else 12))
        style=ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".",background=palette["bg"],foreground=palette["text"],font=self.ui_font(size))
        style.configure("TFrame",background=palette["bg"])
        style.configure("TLabel",background=palette["bg"],foreground=palette["text"])
        style.configure("Hint.TLabel",font=self.ui_font(10))
        style.configure("Title.TLabel",font=self.ui_font(18,"bold"))
        style.configure("Accent.TLabel",foreground="#169b79",font=self.ui_font(11,"bold"))
        style.configure("Card.TFrame",background=palette["panel"])
        style.configure("Card.TLabel",background=palette["panel"],font=self.ui_font(10))
        style.configure("Value.TLabel",background=palette["panel"],font=self.ui_font(18,"bold"))
        style.configure("TButton",padding=(10,9 if self.touch.get() else 6))
        style.configure("MenuHeader.TButton",font=menu_font,padding=(14,9 if self.touch.get() else 7),
                        width=0,relief="flat",borderwidth=0,background=palette["bg"])
        style.configure("MenuItem.TButton",font=menu_font,padding=(14,10 if self.touch.get() else 7),
                        anchor="w",background=palette["panel"])
        style.map("MenuItem.TButton",background=[("pressed","#226b85"),("active",palette["grid"])],
                  foreground=[("pressed","#ffffff")])
        style.configure("Accent.TButton",background="#087d61",foreground="#ffffff")
        style.configure("Ramp.TButton",background="#087d61",foreground="#ffffff",
                        font=self.ui_font(13,"bold"),padding=(14,8))
        style.map("Ramp.TButton",background=[("active","#0a916f"),("disabled",palette["grid"])],
                  foreground=[("active","#ffffff"),("disabled",palette["muted"])])
        style.configure("Control.TLabel",font=self.ui_font(14 if self.touch.get() else 13))
        style.configure("Ramp.TLabel",font=self.ui_font(13 if self.touch.get() else 12))
        style.configure("Ramp.TLabelframe.Label",font=self.ui_font(13,"bold"))
        style.configure("Ramp.TEntry",padding=(8,5 if self.touch.get() else 4))
        style.configure("Axis.TLabel",font=self.ui_font(12,"bold"))
        style.configure("Axis.TCombobox",padding=(6,5 if self.touch.get() else 4),arrowsize=20)
        style.configure("Control.TLabelframe.Label",font=self.ui_font(14,"bold"))
        # Keep comfortable touch areas even with moderately sized numeric text.
        style.configure("Control.TEntry",padding=(10,7 if self.touch.get() else 6))
        style.configure("Control.TButton",padding=(12,8 if self.touch.get() else 7))
        style.configure("Stop.TButton",background="#b83f3c",foreground="#ffffff",font=self.ui_font(12,"bold"),padding=(16,10))
        style.map("Accent.TButton",background=[("active","#0a916f"),("disabled",palette["grid"])])
        style.map("Stop.TButton",background=[("active","#d1504d")],foreground=[("active","#ffffff")])
        style.configure("TNotebook",background=palette["bg"])
        style.configure("TNotebook.Tab",padding=(20,8))
        style.map("TNotebook.Tab",background=[("selected",palette["panel"])])
        style.configure("TEntry",fieldbackground=palette["panel"],foreground=palette["text"],insertcolor=palette["text"])
        style.configure("TCombobox",fieldbackground=palette["panel"],foreground=palette["text"],padding=4)
        style.map("TCombobox",fieldbackground=[("readonly",palette["panel"])],foreground=[("readonly",palette["text"])],
                  selectbackground=[("readonly",palette["panel"])],selectforeground=[("readonly",palette["text"])])
        style.configure("Treeview",background=palette["panel"],fieldbackground=palette["panel"],foreground=palette["text"],rowheight=30)
        style.map("Treeview",background=[("selected","#226b85")],foreground=[("selected","#ffffff")])
        self.root.configure(bg=palette["bg"])
        self.root.option_add("*TCombobox*Listbox.background",palette["panel"])
        self.root.option_add("*TCombobox*Listbox.foreground",palette["text"])
        self.root.option_add("*TCombobox*Listbox.font",self.ui_font(size))
        self.slider.configure(bg=palette["bg"],fg=palette["text"],troughcolor=palette["grid"],activebackground="#18a882")
        self.compact_layout()
        self.save_preferences()
        self.draw_charts()

    def on_resize(self,event):
        if event.widget!=self.root:return
        if hasattr(self,"tap_menu") and self.tap_menu.panel is not None:self.tap_menu.dismiss()
        compact=event.height<720
        self.review_details.configure(wraplength=max(600,event.width-40))
        self.retention_label.configure(wraplength=max(600,event.width-40))
        if compact!=self.compact:
            self.compact=compact
            self.compact_layout()

    def compact_layout(self):
        # Stable control heights avoid a jump in chart space at a resize breakpoint.
        style=ttk.Style(self.root)
        self.body.configure(padding=(8,4))
        self.live.configure(padding=5)
        for key,name in self.metric_names.items():
            name.configure(text={"temperature_c":"Temp","efficiency_g_per_w":"Ratio"}.get(key,METRIC_INFO[key][0]))
            name.pack_configure(side="left",anchor="w",padx=(0,6))
            self.metric_labels[key].pack_configure(side="left",anchor="w")
        self.metrics.grid_configure(pady=(0,4))
        for tile in self.metric_tiles:tile.configure(padding=(6,4))
        style.configure("Value.TLabel",font=self.ui_font(15,"bold"))
        style.configure("TNotebook.Tab",padding=(16,5))
        style.configure("TButton",padding=(8,6 if self.touch.get() else 5))
        style.configure("Stop.TButton",padding=(12,8))
        self.ramp_frame.configure(padding=(6,3))
        self.manual_frame.configure(padding=(6,3))
        self.raw_text.grid_configure(pady=(3,2))
        self.slider.configure(width=36 if self.touch.get() else 32,
                              sliderlength=56 if self.touch.get() else 50)
        self.run_list.configure(height=2 if self.compact else 5)

    def reset_charts(self):
        for spec,y,y2 in ((self.plot_a,"Thrust","None"),(self.plot_b,"Power","Current"),(self.review_plot,"Power","Current")):
            spec["x"].set("Time"); spec["y"].set(y); spec["y2"].set(y2)
        self.draw_charts()

    def draw_charts(self,force=True):
        now=time.monotonic()
        if not force and now<self.next_chart_at:return
        self.next_chart_at=now+1/self.chart_hz.get()
        reviewing=self.notebook.select()==str(self.runs)
        for spec,rows,review in ((self.plot_a,self.rows,False),(self.plot_b,self.rows,False),(self.review_plot,self.review_rows,True)):
            if self.token and not review and len(rows) > 80:
                # Bound display work on the Pi. Recording and limit checks use every sample.
                stride = (len(rows) + 78) // 79
                rows = rows[:-1:stride] + rows[-1:]
            x=AXES[spec["x"].get()]
            if review and x=="t_s": x="run_s"
            spec["chart"].update_data(rows,AXES[spec["y"].get()],x,None if review else 60,
                                     AXES.get(spec["y2"].get()),self.filtered.get(),self.theme.get(),self.grid_lines.get(),
                                     redraw=review==reviewing)

    def require_idle(self,allow_fault=False):
        if self.closing:
            self.show_notice("Application is closing; waiting for saved data to finish.")
            return False
        if self.busy:
            self.show_notice("Wait for the current file operation to finish.")
            return False
        if self.controller.snapshot(self.since)["state"] not in (("IDLE","FAULT") if allow_fault else ("IDLE",)):
            self.show_notice("Stop the motor and reset any fault before this operation.")
            return False
        if not self.controller.wait_for_logs(.1):
            self.show_notice("Finishing the recording; try again shortly.")
            return False
        return True

    def action(self, function):
        try: return function()
        except Exception as exc: self.show_notice(str(exc))

    def show_notice(self, text):
        self.notice,self.notice_until=str(text),time.monotonic()+8
        self.display_status(self.controller.snapshot(self.since))

    def display_status(self,snap):
        state=snap["state"]
        text=snap["message"]
        if state!="FAULT" and (snap.get("sample") or {}).get("temperature_calibration_status")=="outside_range":
            text="Temperature outside calibration range; showing raw C. "+text
        if snap["health_error"] and snap["health_error"] not in text:
            text+=" | "+snap["health_error"]
        if time.monotonic()<self.notice_until and state!="FAULT":
            text=self.notice
        self.status_detail=text
        summary=("OUTPUT STOP UNCONFIRMED: use physical power cutoff."
                 if "OUTPUT STOP UNCONFIRMED" in text else textwrap.shorten(text,width=78,placeholder="…"))
        palette=THEMES[self.theme.get()]
        self.update_widget(self.status_line,text=summary,fg="#ffb5a8" if state=="FAULT" and self.theme.get()=="Dark"
                                   else "#b12f25" if state=="FAULT" else palette["text"])
        self.update_widget(self.badge,text=self.controller.mode.upper()+" / "+state+(" · RECORDING" if snap["recording"] else ""),
                             foreground="#e55b48" if state=="FAULT" else "#169b79")

    def reset_manual_control(self,disable=False):
        self.last_slider_command=None
        if hasattr(self,"slider_drag"):self.slider_drag.cancel()
        if disable:
            if str(self.slider.cget("state"))!="disabled":self.slider.configure(state="disabled")
            for widget in (self.manual_entry,self.apply_btn,self.zero_btn):
                widget.state(["disabled"])
        # Scale.set() is ignored when disabled. Its bound variable still updates the thumb.
        if self.slider_value.get()!=0:self.slider_value.set(0.0)
        if self.manual_value.get()!="0.0":self.manual_value.set("0.0")

    def slider_changed(self, value):
        if str(self.slider.cget("state"))=="disabled" or not self.token: return
        # Pointer input sends immediately. Ignore the later duplicate idle command.
        marker=(self.token,round(float(value),1))
        if getattr(self,"last_slider_command",None)==marker:return
        self.last_slider_command=marker
        self.manual_value.set(f"{float(value):.1f}")
        self.send_target(float(value))

    def send_target(self,target):
        if not self.token:return False
        try:
            self.seq+=1
            self.controller.command(self.client,self.token,self.seq,target)
            return True
        except Exception as exc:
            self.controller.stop("UI command failed: "+str(exc),fault=True)
            self.token=None
            self.reset_manual_control(disable=True)
            self.show_notice(str(exc))
            return False

    def apply_manual(self):
        try:
            target=float(self.manual_value.get())
            if not self.token or self.controller.snapshot(self.since)["state"]!="ARMED":
                raise ValueError("Arm the motor before setting manual PWM")
            from .config import number
            number(target,"Manual PWM",0,self.config["limits"]["max_throttle_pct"])
            target=round(target,1)
            if self.send_target(target):
                self.slider_value.set(target)
                self.manual_value.set(f"{target:.1f}")
        except ValueError as exc: self.show_notice(str(exc))

    def zero(self):
        self.send_target(0)
        self.reset_manual_control()

    def prepare_run(self,ramp):
        if self.closing:return
        if self.controller.state=="FAULT":
            self.reset_manual_control(disable=True)
            self.action(self.controller.reset)
            self.refresh(schedule=False)
            return
        if not self.require_idle(): return
        try:
            plan=dict(target_pct=float(self.ramp_target.get()),ramp_rate_pct_s=float(self.ramp_rate.get()),
                      hold_seconds=float(self.ramp_hold.get())) if ramp else None
            # Validate before asking for specimen details.
            if plan:
                from .config import number
                number(plan["target_pct"],"Ramp target",0,self.config["limits"]["max_throttle_pct"])
                number(plan["ramp_rate_pct_s"],"Ramp rate",.1,self.config["limits"]["ramp_up_pct_per_second"])
                number(plan["hold_seconds"],"Hold seconds",0,86400)
        except ValueError as exc:
            self.show_notice(str(exc)); return
        self.edit_specimen(on_accept=lambda:self.arm(plan),start=True)

    def arm(self,plan=None):
        try:
            if not self.require_idle(): return
            self.seq=0
            self.reset_manual_control(disable=True)
            self.token=self.controller.arm(self.client,self.run_label.get(),self.specimen,plan)
            self.last_heartbeat_at=time.monotonic()
            self.heartbeat_max_gap=self.callback_max_time=0.0
            self.slowest_callback="None"
            self.notebook.select(self.live)
        except Exception as exc: self.show_notice(str(exc))

    def stop(self):
        self.token=None
        self.controller.stop()
        self.reset_manual_control(disable=True)
        self.display_status(self.controller.snapshot(self.since))

    def heartbeat(self,schedule=True):
        if self.closed:return
        now=time.monotonic()
        gap=now-self.last_heartbeat_at
        self.last_heartbeat_at=now
        self.heartbeat_gap=gap
        if self.token:self.heartbeat_max_gap=max(self.heartbeat_max_gap,gap)
        if gap>.5:
            print(f"UI heartbeat interval {gap:.3f}s (expected 0.200s)",file=sys.stderr,flush=True)
        if self.token:
            snap=self.controller.snapshot(self.since,include_history=False)
            if snap["state"] not in ("ARMING","ARMED") or snap["run_id"]!=self.token:
                self.token=None
                self.reset_manual_control(disable=True)
            else:
                try:
                    self.seq+=1
                    self.controller.command(self.client,self.token,self.seq,None)
                except Exception as exc:
                    self.token=None
                    self.controller.stop("UI heartbeat error: "+str(exc),fault=True)
                    self.reset_manual_control(disable=True)
        if schedule:self.later(200,self.heartbeat)

    def refresh(self,schedule=True):
        if self.closed:return
        snap=self.controller.snapshot(self.since)
        self.status=snap
        self.since=snap["seq"]
        self.rows=(snap["history"] if self.controller.mode=="live" else self.rows+snap["history"])[-1400:]
        state=snap["state"]
        owns=state=="ARMED" and self.token==snap["run_id"] and bool(self.token)
        # Preserve Tk's enabled "active" highlight during contact/hover.
        slider_disabled=str(self.slider.cget("state"))=="disabled"
        if owns and slider_disabled:self.slider.configure(state="normal")
        elif not owns and not slider_disabled:self.slider.configure(state="disabled")
        for widget in (self.manual_entry,self.apply_btn,self.zero_btn):
            widget.state(["!disabled" if owns else "disabled"])
        if state not in ("ARMING","ARMED"):
            self.token=None
            self.reset_manual_control(disable=True)
            if snap["last_run_id"] and snap["last_run_id"]!=self.last_completed:
                self.last_completed=snap["last_run_id"]
                match=re.fullmatch(r"Test (\d+)",self.run_label.get())
                if match:self.run_label.set(f"Test {int(match[1])+1}")
        self.update_widget(self.arm_btn,text="RESET FAULT" if state=="FAULT" else "ARM MANUAL")
        for widget,enabled in ((self.arm_btn,state in ("IDLE","FAULT")),(self.ramp_btn,state=="IDLE"),
                               (self.tare_btn,state=="IDLE"),(self.specimen_btn,state in ("IDLE","FAULT"))):
            widget.state(["!disabled" if enabled and not (self.busy or self.closing) else "disabled"])
        self.display_status(snap)
        if self.controller.mode=="live":
            for control in (self.arm_btn,self.ramp_btn):control.state(["disabled"])
        pwm=f"{snap['pulse_us']} us" if snap["pulse_us"] else "off"
        self.update_widget(self.applied_text,text=f"Manual · Applied {snap['output_pct']:.1f}% / Target {snap['target_pct']:.1f}% / PWM {pwm}")
        row=snap["sample"]
        if row:
            for key,widget in self.metric_labels.items():
                value=row.get("filtered_"+key,row.get(key)) if self.filtered.get() else row.get(key)
                self.update_widget(widget,text=(f"{value:.2f}" if value is not None else "--")+" "+METRIC_INFO[key][1])
            filt=self.config.get("filter",{"kind":"off"})
            kind=filt["kind"]
            detail=f"{filt.get('cutoff_hz',2):g} Hz" if kind=="butterworth" else f"m={filt.get('window_m',3)}" if kind=="moving_average" else ""
            chart_status = "Reduced-detail live charts" if self.token else "60 s live window · Tap to inspect"
            self.update_widget(self.raw_text,text=f"{'Filtered' if self.filtered.get() else 'Raw'} view · {kind} {detail} · {self.config['sample_hz']:g} samples/s · {chart_status}")
        if self.job_result is not None:
            ok,result,callback=self.job_result
            self.job_result=None
            self.busy=False
            if ok:
                callback(result)
            else:self.show_notice("Operation failed: "+str(result))
        # Save-and-exit callbacks can destroy the widgets during this refresh.
        if self.closed:return
        if self.notebook.select()==str(self.live):self.draw_charts(force=False)
        if schedule:self.later(200,self.refresh)

    def on_tab(self,_=None):
        if not hasattr(self,"live"):return
        if self.notebook.select()!=str(self.live) and self.token:self.stop()
        if self.notebook.select()==str(self.runs):self.refresh_runs()
        self.draw_charts()

    def on_unmap(self,event):
        if event.widget==self.root and self.token:self.stop()

    def toggle_fullscreen(self):
        if self.closing:return
        self.fullscreen=not self.fullscreen
        self.root.attributes("-fullscreen",self.fullscreen)

    def run_job(self,function,callback,message):
        if self.busy or self.closing:return
        self.busy=True
        self.show_notice(message)
        def worker():
            try: result=(True,function(),callback)
            except Exception as exc:result=(False,exc,callback)
            self.job_result=result
        self.job=threading.Thread(target=worker,name="library-operation",daemon=True)
        self.job.start()

    def refresh_runs(self):
        if self.busy:return
        selected=set(self.run_list.selection())
        self.run_metadata=self.library.list()
        self.run_list.delete(*self.run_list.get_children())
        for meta in self.run_metadata:
            self.run_list.insert("", "end",iid=meta["id"],values=(f"{meta.get('label','Run')} · {format_mst(meta.get('started_utc'))}",
                                 meta.get("mode","?"),summary(meta.get("specimen",{})),self.library.status(meta)))
            if meta["id"] in selected:self.run_list.selection_add(meta["id"])
        if self.library.errors:self.show_notice("Some run files could not be read: "+self.library.errors[0])

    def selected_ids(self):
        return list(self.run_list.selection())

    def select_run(self,_=None):
        ids=self.selected_ids()
        if not ids or self.busy:return
        meta=self.library.get(ids[0])
        self.selected_run=meta
        def complete(result):
            selected=self.selected_ids()
            if selected and selected[0]!=ids[0]:
                self.select_run()
                return
            self.review_rows,total=result
            self.review_details.configure(text=f"{meta.get('label','Run')} · {summary(meta.get('specimen',{}))} · {total:,} recorded / {len(self.review_rows):,} plotted samples · {meta.get('stop_reason') or 'Incomplete'}")
            self.draw_charts()
            self.show_notice("Run loaded; tap the chart to inspect samples.")
        self.run_job(lambda:self.library.chart_rows(ids[0]),complete,"Loading run...")

    def save_as(self,ids=None,on_success=None):
        if not self.require_idle(allow_fault=True):return
        if ids==[]:self.show_notice("Select at least one run in the library.");return
        destination=filedialog.asksaveasfilename(parent=self.root,title="Save all test data",defaultextension=".dmtest",
                                               initialfile="motor-tests.dmtest",filetypes=[("Motor test archive","*.dmtest")])
        if not destination:return
        def complete(count):
            self.refresh_runs()
            self.show_notice(f"Saved {count} run(s) to {destination}")
            if on_success:on_success()
        self.run_job(lambda:self.library.save_bundle(destination,ids),complete,"Saving complete recordings and settings...")

    def export_csv(self,ids=None):
        if not self.require_idle(allow_fault=True):return
        if ids==[]:self.show_notice("Select at least one run in the library.");return
        destination=filedialog.asksaveasfilename(parent=self.root,title="Export measurements and motor details",defaultextension=".csv",
                                               initialfile="motor-tests.csv",filetypes=[("CSV data","*.csv")])
        if destination:
            self.run_job(lambda:self.library.export_csv(destination,ids),
                         lambda count:self.show_notice(f"Exported {count:,} samples to {destination}"),"Exporting full-resolution CSV...")

    def open_bundle(self):
        if not self.require_idle(allow_fault=True):return
        source=filedialog.askopenfilename(parent=self.root,title="Open motor test archive",filetypes=[("Motor test archive","*.dmtest")])
        if source:
            def complete(ids):
                self.refresh_runs()
                self.notebook.select(self.runs)
                self.show_notice(f"Opened {len(ids)} run(s); imported copies are retained locally.")
            self.run_job(lambda:self.library.import_bundle(source),complete,"Opening test archive...")

    def discard_selected(self):
        if not self.require_idle(allow_fault=True):return
        ids=self.selected_ids()
        for run_id in ids:self.action(lambda run_id=run_id:self.library.update(run_id,discarded=True))
        self.review_rows=[]
        self.refresh_runs()
        self.draw_charts()
        self.show_notice(f"Discarded {len(ids)} run(s). Restore them from Tools; temporary runs still expire after 3 days.")

    def restore_dialog(self):
        if not self.require_idle(allow_fault=True):return
        dialog=self.dialog("Restore discarded runs")
        rows=self.library.list(discarded=True)
        box=tk.Listbox(dialog,selectmode="extended",width=70,height=12,exportselection=False)
        box.pack(fill="both",expand=True,padx=15,pady=15)
        for meta in rows:box.insert("end",f"{meta.get('label')} · {format_mst(meta.get('started_utc'))} · {meta['id'].rsplit('-',1)[-1]}")
        def restore():
            for index in box.curselection():self.library.update(rows[index]["id"],discarded=False)
            dialog.destroy();self.refresh_runs()
        ttk.Button(dialog,text="Restore selected",command=restore).pack(pady=(0,15))

    def expire_runs(self):
        if self.closed:return
        if not self.busy and self.controller.state=="IDLE":
            removed=self.library.expire()
            if removed:
                self.refresh_runs()
                self.show_notice(f"Removed {len(removed)} expired temporary run(s).")
        self.later(60000,self.expire_runs)

    def dialog(self,title,parent=None):
        owner=parent or self.root
        dialog=tk.Toplevel(owner)
        dialog.title(title)
        dialog.transient(owner)
        dialog.grab_set()
        dialog.configure(bg=THEMES[self.theme.get()]["bg"])
        dialog.bind("<Escape>",lambda e:dialog.destroy())
        if parent is not None:
            def restore_grab(event):
                if event.widget==dialog and parent.winfo_exists():
                    parent.grab_set()
            dialog.bind("<Destroy>",restore_grab,add="+")
        dialog.maxsize(self.root.winfo_screenwidth()-20,self.root.winfo_screenheight()-60)
        def center(event):
            if event.widget!=dialog:return
            width,height=dialog.winfo_width(),dialog.winfo_height()
            x=max(0,min(self.root.winfo_screenwidth()-width-20,self.root.winfo_x()+(self.root.winfo_width()-width)//2))
            y=max(0,min(self.root.winfo_screenheight()-height-60,self.root.winfo_y()+(self.root.winfo_height()-height)//2))
            dialog.geometry(f"+{x}+{y}")
        dialog.bind("<Map>",center,add="+")
        return dialog

    def update_specimen_summary(self):
        self.specimen_label.configure(text=textwrap.shorten(summary(self.specimen),width=46,placeholder="…"))

    def edit_specimen(self,on_accept=None,start=False,meta=None):
        if not self.require_idle(allow_fault=not start):return
        editor=self.metadata_editor=SpecimenEditor(self,on_accept,start,meta)
        self.metadata_dialog,self.metadata_vars=editor.dialog,editor.values
        self.metadata_commit=editor.commit

    def edit_selected(self):
        ids=self.selected_ids()
        if len(ids)!=1:self.show_notice("Select one completed run to edit its motor and propeller details.");return
        self.edit_specimen(meta=self.library.get(ids[0]))

    def test_settings(self):
        if not self.require_idle():return
        dialog=self.dialog("Test settings & operating limits")
        frame=ttk.Frame(dialog,padding=18)
        frame.pack(fill="both",expand=True)
        fields=[("max_throttle_pct","Maximum PWM (%)"),("ramp_up_pct_per_second","Maximum upward ramp (%/s)"),
                ("max_current_a","Maximum current (A)"),("min_voltage_v","Minimum supply (V)"),
                ("max_voltage_v","Maximum supply (V)"),("max_thrust_n","Maximum absolute thrust (N)"),
                ("max_temperature_c","Maximum temperature (C)")]
        variables={}
        for i,(key,text) in enumerate(fields):
            ttk.Label(frame,text=text).grid(row=i,column=0,sticky="w",pady=6,padx=(0,20))
            variables[key]=tk.StringVar(value=str(self.config["limits"][key]))
            ttk.Entry(frame,textvariable=variables[key],width=14).grid(row=i,column=1,pady=6)
        ttk.Label(frame,text="Raw readings drive protective limits. PWM increases obey the configured rate.\nAcquisition, wiring and calibration are edited in config.json with the app closed.",
                  wraplength=530).grid(row=8,column=0,columnspan=2,sticky="w",pady=10)
        persist=tk.BooleanVar(value=True)
        ttk.Checkbutton(frame,text="Save as defaults in config.json",variable=persist).grid(row=9,column=0,columnspan=2,sticky="w")
        error=ttk.Label(frame,text="",foreground="#c04736",wraplength=530)
        error.grid(row=10,column=0,columnspan=2,sticky="w",pady=8)
        def apply():
            try:
                candidate=copy.deepcopy(self.config)
                for key,var in variables.items():candidate["limits"][key]=float(var.get())
                candidate["test"]=dict(target_pct=float(self.ramp_target.get()),ramp_rate_pct_s=float(self.ramp_rate.get()),
                                       hold_seconds=float(self.ramp_hold.get()))
                self.apply_settings(candidate,persist.get())
                self.slider.configure(to=self.config["limits"]["max_throttle_pct"])
                dialog.destroy()
                self.show_notice("Test settings applied. Main-screen ramp values are the saved defaults.")
            except (ValueError,OSError) as exc:error.configure(text=str(exc))
        ttk.Button(frame,text="Apply settings",command=apply).grid(row=11,column=0,columnspan=2,sticky="e")

    def apply_settings(self,candidate,persist):
        from .config import validate
        validate(candidate,hardware=self.controller.mode=="hardware")
        if persist:atomic_json(self.config_path,candidate)
        self.controller.configure_test(candidate)

    def filter_settings(self):
        if not self.require_idle():return
        dialog=self.dialog("Digital filtering")
        frame=ttk.Frame(dialog,padding=20)
        frame.pack(fill="both",expand=True)
        current=self.config.get("filter",{"kind":"off","cutoff_hz":2,"window_m":3})
        kind=tk.StringVar(value=current["kind"])
        cutoff=tk.StringVar(value=str(current.get("cutoff_hz",2)))
        window=tk.StringVar(value=str(current.get("window_m",3)))
        for i,(text,var,choices) in enumerate((("Filter",kind,["off","moving_average","butterworth"]),
                                              ("Low-pass cutoff (Hz)",cutoff,None),("Moving-average window m",window,None))):
            ttk.Label(frame,text=text).grid(row=i,column=0,sticky="w",pady=8,padx=(0,20))
            widget=ttk.Combobox(frame,textvariable=var,values=choices,state="readonly",width=20) if choices else ttk.Entry(frame,textvariable=var,width=22)
            widget.grid(row=i,column=1,pady=8)
        text=(f"Analog acquisition: {self.config['sample_hz']:g} samples/second per channel.\n\n"
              "Butterworth: a causal 2nd-order low-pass; 2 Hz is the -3 dB cutoff. It adds delay.\n"
              "Moving average: average the last m samples. m = 3 does not mean a 2 Hz cutoff.\n"
              "At 500 samples/s, m = 3 spans 6 ms. The two filter choices are alternatives.\n\n"
              "Raw ADC volts, unfiltered engineering values, filtered values, and filter settings are saved.\n"
              "Protective limits use raw readings. Temperature is held from the separate 1 Hz sensor.\n"
              "Digital filtering cannot undo aliasing; verify analog conditioning and acquisition on the Pi.")
        ttk.Label(frame,text=text,wraplength=590).grid(row=3,column=0,columnspan=2,pady=12,sticky="w")
        persist=tk.BooleanVar(value=True)
        ttk.Checkbutton(frame,text="Save as defaults",variable=persist).grid(row=4,column=0,columnspan=2,sticky="w")
        error=ttk.Label(frame,text="",foreground="#c04736",wraplength=590)
        error.grid(row=5,column=0,columnspan=2,sticky="w",pady=8)
        def apply():
            try:
                candidate=copy.deepcopy(self.config)
                candidate["filter"]=validate_filter(dict(kind=kind.get(),cutoff_hz=float(cutoff.get()),window_m=int(window.get())),candidate["sample_hz"])
                self.apply_settings(candidate,persist.get())
                dialog.destroy()
                self.show_notice("Filter applied. View controls whether charts show raw or filtered values.")
            except (ValueError,OSError) as exc:error.configure(text=str(exc))
        ttk.Button(frame,text="Apply filter",command=apply).grid(row=6,column=0,columnspan=2,sticky="e")

    def show_help(self,name):
        path=self.project_dir/"docs"/name
        if not path.exists():path=self.project_dir/name
        try:self.show_text(name.replace(".md","").replace("_"," ").title(),path.read_text(encoding="utf-8-sig"))
        except OSError as exc:self.show_notice(str(exc))

    def show_text(self,title,content):
        if not self.require_idle(allow_fault=True):return
        dialog=self.dialog(title)
        dialog.geometry("850x620")
        palette=THEMES[self.theme.get()]
        text=tk.Text(dialog,wrap="word",font=("TkDefaultFont",12),padx=20,pady=18,
                     background=palette["panel"],foreground=palette["text"],relief="flat")
        scroll=ttk.Scrollbar(dialog,command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        text.pack(fill="both",expand=True)
        text.insert("1.0",content)
        text.configure(state="disabled")
        ttk.Button(dialog,text="Close",command=dialog.destroy).pack(pady=10)

    def callback_error(self,exc_type,exc,tb):
        self.token=None
        self.controller.stop("Interface error: "+str(exc),fault=True)
        self.reset_manual_control(disable=True)
        self.show_notice("Interface error: "+str(exc))
        import traceback
        traceback.print_exception(exc_type,exc,tb)

    def close(self,prompt=True):
        if self.closed:return
        self.tap_menu.dismiss()
        stop_unconfirmed = "OUTPUT STOP UNCONFIRMED"
        if stop_unconfirmed not in getattr(self, "status_detail", "") and not self.closing:
            self.stop()
        if prompt and stop_unconfirmed in getattr(self, "status_detail", ""):
            if messagebox.askyesno(
                "Exit fixture",
                "Switch off motor power at the external cutoff. Is motor power off?\n\n"
                "Yes closes the app and keeps recorded data locally. If cleanup stalls, "
                "the last samples may be incomplete.",
                parent=self.root, default="no",
            ):
                self.close_after_cutoff()
            return
        if self.closing:
            self.close_prompt=self.close_prompt and prompt
            return
        # Restore window decorations before showing a modal on fullscreen desktops.
        self.fullscreen=False
        self.root.attributes("-fullscreen",False)
        self.closing=True
        self.close_prompt=prompt
        for widget in (self.arm_btn,self.ramp_btn,self.tare_btn,self.specimen_btn):
            widget.configure(state="disabled")
        self.show_notice("Closing application...")
        # Let Tk unpost the File menu before taking a dialog grab or destroying Tk.
        self.later(0,self.continue_close)

    def close_after_cutoff(self):
        self.closed = True
        self.token = None
        self.root.withdraw()
        worker = threading.Thread(target=self.controller.close, daemon=True)
        worker.start()
        worker.join(timeout=5)
        if worker.is_alive():
            # Motor supply is physically off. The daemon or recorder may be blocked.
            os._exit(1)
        self.root.destroy()

    def continue_close(self):
        if self.closed:return
        if self.busy:
            self.show_notice("Exiting after the current file operation finishes...")
            self.later(100,self.continue_close)
            return
        if not self.controller.wait_for_logs(0):
            self.show_notice("Motor stopped. Finishing the recording before exiting...")
            self.later(100,self.continue_close)
            return
        pending=self.library.pending() if self.close_prompt else []
        self.closing=False
        if pending:
            self.close_checklist(pending)
        else:self.finish_close()

    def close_checklist(self,pending):
        if hasattr(self,"close_dialog") and self.close_dialog.winfo_exists():
            self.close_dialog.lift();self.close_dialog.focus_set();return
        dialog=self.dialog("Save completed test runs")
        self.close_dialog=dialog
        dialog.geometry("820x510")
        ttk.Label(dialog,text=f"{len(pending)} test run(s) completed. Which would you like to save?",style="Title.TLabel",
                  wraplength=770).pack(fill="x",padx=20,pady=(20,10))
        area=ttk.Frame(dialog)
        area.pack(fill="both",expand=True,padx=20)
        canvas=tk.Canvas(area,highlightthickness=0,bg=THEMES[self.theme.get()]["bg"])
        scroll=ttk.Scrollbar(area,command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        canvas.pack(side="left",fill="both",expand=True)
        frame=ttk.Frame(canvas)
        canvas.create_window(0,0,window=frame,anchor="nw")
        frame.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")))
        variables={}
        for meta in pending:
            var=tk.BooleanVar(value=True)
            variables[meta["id"]]=var
            ttk.Checkbutton(frame,text=f"{meta.get('label','Test')} · {format_mst(meta.get('started_utc'))} · {meta.get('mode','')}\n{summary(meta.get('specimen',{}))} · {self.library.status(meta)}",
                            variable=var).pack(anchor="w",fill="x",pady=7)
        ttk.Label(dialog,text="Unsaved, unidentified runs expire 3 days after completion. Identified runs are retained.\nUnchecked runs keep their current retention. Discarded runs can be restored before they expire.",
                  wraplength=770).pack(fill="x",padx=20,pady=12)
        actions=ttk.Frame(dialog,padding=(15,10))
        actions.pack(fill="x")
        def selected():return [key for key,var in variables.items() if var.get()]
        def save():
            ids=selected()
            if not ids:return
            dialog.grab_release()
            dialog.destroy()
            self.save_as(ids,on_success=self.finish_close)
        def discard():
            for key in selected():self.library.update(key,discarded=True)
            dialog.destroy();self.finish_close()
        ttk.Button(actions,text="Cancel",command=dialog.destroy).pack(side="left")
        ttk.Button(actions,text="Keep locally & close",command=self.finish_close).pack(side="left",padx=8)
        ttk.Button(actions,text="Discard checked & close",command=discard).pack(side="left")
        ttk.Button(actions,text="Save checked & close...",command=save,style="Accent.TButton").pack(side="right")
        self.close_vars=variables
        def focus(event):
            if event.widget==dialog:
                dialog.lift()
                dialog.focus_set()
        dialog.bind("<Map>",focus,add="+")

    def finish_close(self):
        if self.closed:return
        self.tap_menu.dismiss()
        self.closed=True
        self.token=None
        for identifier in self.after_ids:
            try:self.root.after_cancel(identifier)
            except tk.TclError:pass
        try:
            self.controller.close()
        except Exception:
            import traceback
            traceback.print_exc()  # Also captured in runs/launcher.log on the Pi.
        finally:
            self.root.destroy()

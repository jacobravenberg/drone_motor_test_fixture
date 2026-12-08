"""Real MCC input diagnostics without importing or constructing a PWM driver."""
import csv
import json
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, font as tkfont
from .hardware import MCCSensors
from .charts import TrendChart
from .touch import TouchInput, TapMenu
from . import BUILD
from .calibration import diagnostic_fields

SIGNALS = {
    "raw_thrust_v": ("Load input", "ADC V", "#18a882"),
    "raw_current_v": ("Current input", "ADC V", "#e37c44"),
    "raw_voltage_v": ("Voltage input", "ADC V", "#8e82df"),
    "temperature_c": ("Temperature", "C", "#ba9123"),
}
EXPORT_FIELDS = ["utc", "t_s", "sample_index", *SIGNALS, "temperature_age_s",
                 "raw_temperature_c", "corrected_temperature_c", "temperature_calibration_status", "calibrated_thrust_n", "load_calibration_status",
                 "temperature_error", "input_warning", "mode", "configuration_json"]


class SensorReader:
    """Keep a bounded diagnostic history; do all device I/O on one worker."""
    def __init__(self, config, factory=MCCSensors):
        self.config, self.factory = config, factory
        self.lock = threading.Lock()
        self.halt = threading.Event()
        self.thread = None
        self.rows = deque(maxlen=1200)
        self.latest = None
        self.state, self.error = "PAUSED", ""

    def start(self):
        if self.thread is not None and self.thread.is_alive():
            return False
        self.halt.clear()
        with self.lock:
            self.rows.clear()
            self.latest = None
            self.state, self.error = "CONNECTING", ""
        self.thread = threading.Thread(target=self._read, name="sensor-monitor", daemon=True)
        self.thread.start()
        return True

    def _read(self):
        sensors = None
        epoch = time.monotonic()
        utc_epoch = datetime.now(timezone.utc)
        last_history = float("-inf")
        try:
            sensors = self.factory(self.config, raw_only=True)
            while not self.halt.is_set():
                batch = sensors.read_batch(0)
                for sample in batch:
                    at = sample["_sample_at"]
                    row = dict(sample, t_s=at-epoch, utc=(utc_epoch+timedelta(seconds=at-epoch)).isoformat(),
                               mode="sensor_monitor")
                    row.update(diagnostic_fields(row,self.config))
                    with self.lock:
                        self.latest = row
                        self.state = "LIVE"
                        if at-last_history >= .049:
                            last_history = at
                            self.rows.append(row)
        except Exception as exc:
            with self.lock:
                self.error, self.state = str(exc), "ERROR"
        finally:
            if sensors is not None:
                try:
                    sensors.close()
                except Exception as exc:
                    with self.lock:
                        self.error = self.error or "Input cleanup failed: " + str(exc)
                        self.state = "ERROR"
            with self.lock:
                if self.state != "ERROR":
                    self.state = "PAUSED"

    def snapshot(self):
        with self.lock:
            return dict(state=self.state, error=self.error, latest=self.latest, rows=list(self.rows))

    def stop(self):
        self.halt.set()

    def close(self):
        self.stop()
        if self.thread is not None:
            self.thread.join(timeout=1)

    def export(self, destination):
        rows = self.snapshot()["rows"]
        if not rows:
            raise ValueError("No measured readings to export yet")
        configuration = json.dumps(self.config, separators=(",", ":"), allow_nan=False)
        with Path(destination).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, EXPORT_FIELDS, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow(dict(row, configuration_json=configuration))
        return len(rows)


class SensorMonitorApp:
    def __init__(self, root, reader, project_dir, config_path, fullscreen=False):
        self.root, self.reader = root, reader
        self.project_dir, self.config_path = Path(project_dir), Path(config_path)
        self.closed = self.reconnect_requested = False
        self.fullscreen = fullscreen
        self.next_chart = 0
        self.notice = ""
        root.title("Drone Motor Test Fixture - REAL SENSORS (motor disabled)")
        root.geometry("1024x600")
        root.minsize(1000,600)
        root.attributes("-fullscreen", fullscreen)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Control-q>", lambda e:self.close())
        root.bind("<F11>", lambda e:self.toggle_fullscreen())
        root.bind("<Escape>", lambda e:self.stop())
        family=tkfont.nametofont("TkDefaultFont",root=root).actual("family")
        self.font=tkfont.Font(root=root,family=family,size=13)
        self.large_font=tkfont.Font(root=root,family=family,size=18,weight="bold")
        style=ttk.Style(root)
        style.theme_use("clam")
        style.configure(".",font=self.font,background="#eef2f5",foreground="#1b3040")
        style.configure("TButton",padding=(12,8))
        style.configure("MenuHeader.TButton",padding=(12,8),width=0)
        style.configure("MenuItem.TButton",padding=(14,10),anchor="w")
        self.menu_bar=ttk.Frame(root)
        self.menu_bar.pack(fill="x")
        self.menus, self.menu_buttons = {}, {}
        for name in ("File","Edit","View","Tools","Help"):
            self.menus[name]=tk.Menu(root,tearoff=False)
            button=ttk.Button(self.menu_bar,text=name,style="MenuHeader.TButton",command=lambda n=name:self.open_menu(n))
            button.pack(side="left")
            self.menu_buttons[name]=button
        self.menus["File"].add_command(label="Export displayed readings to CSV...",command=self.export_csv)
        self.menus["File"].add_command(label="Exit",command=self.close,accelerator="Ctrl+Q")
        self.menus["Edit"].add_command(label="Input configuration...",command=self.show_configuration)
        self.menus["View"].add_command(label="Full screen",command=self.toggle_fullscreen,accelerator="F11")
        self.menus["Tools"].add_command(label="Reconnect inputs",command=self.reconnect)
        self.menus["Help"].add_command(label="Real sensor setup",command=self.show_help)
        self.stop_btn=ttk.Button(self.menu_bar,text="PAUSE INPUTS",command=self.stop)
        self.stop_btn.pack(side="right",padx=8,pady=4)
        ttk.Button(self.menu_bar,text="Reconnect",command=self.reconnect).pack(side="right")
        body=ttk.Frame(root,padding=10)
        body.pack(fill="both",expand=True)
        ttk.Label(body,text="REAL SENSORS  ·  Motor output disabled",font=self.large_font).pack(anchor="w")
        ttk.Label(body,text="Analog readings are input volts. Load force, current in amps and battery voltage require calibration.").pack(anchor="w",pady=(3,8))
        cards=ttk.Frame(body)
        cards.pack(fill="x")
        self.values={}
        cfg=reader.config
        channels=[cfg["channels"][m]["channel"] for m in ("thrust_n","current_a","voltage_v")]
        channels.append(cfg["mcc134"]["channel"])
        for i,(key,(name,unit,color)) in enumerate(SIGNALS.items()):
            cards.columnconfigure(i,weight=1,uniform="card")
            card=ttk.Frame(cards,padding=8)
            card.grid(row=0,column=i,sticky="nsew")
            ttk.Label(card,text=name).pack(anchor="w")
            board="MCC134" if key=="temperature_c" else "MCC128"
            ttk.Label(card,text=f"{board} address {cfg[board.lower()]['address']} / CH{channels[i]}").pack(anchor="w")
            self.values[key]=ttk.Label(card,text="-- "+unit,font=self.large_font,foreground=color)
            self.values[key].pack(anchor="w")
        options=ttk.Frame(body)
        options.pack(fill="x",pady=8)
        analog={info[0]:key for key,info in SIGNALS.items() if key!="temperature_c"}
        self.analog=analog
        self.primary=tk.StringVar(value="Load input")
        self.secondary=tk.StringVar(value="Current input")
        for name,var,choices in (("Analog Y",self.primary,list(analog)),("Y2",self.secondary,["None",*analog])):
            ttk.Label(options,text=name).pack(side="left",padx=(0,8))
            box=ttk.Combobox(options,textvariable=var,values=choices,state="readonly",width=18,font=self.font)
            box.pack(side="left",padx=(0,16))
            box.bind("<<ComboboxSelected>>",lambda e:self.draw(self.reader.snapshot()["rows"]))
        plots=ttk.Frame(body)
        plots.pack(fill="both",expand=True)
        plots.columnconfigure(0,weight=1,uniform="plot")
        plots.columnconfigure(1,weight=1,uniform="plot")
        plots.rowconfigure(0,weight=1)
        self.analog_chart=TrendChart(plots,"raw_thrust_v",metric_info=SIGNALS)
        self.temp_chart=TrendChart(plots,"temperature_c",metric_info=SIGNALS)
        self.analog_chart.grid(row=0,column=0,sticky="nsew",padx=(0,8))
        self.temp_chart.grid(row=0,column=1,sticky="nsew")
        self.status=ttk.Label(body,text="Connecting to MCC inputs...",wraplength=970)
        self.status.pack(fill="x",pady=(8,3))
        ttk.Label(body,text="60-second display · up to 20 displayed points/s · CSV exports displayed points only · No automatic run recording").pack(anchor="w")
        self.touch_input=TouchInput(root,self.stop_btn)
        self.tap_menu=TapMenu(self)
        self.tap_menu.warm()
        root.bind("<Configure>",self.resize,add="+")
        reader.start()
        self.after_id=root.after(100,self.refresh)

    def open_menu(self,name):
        self.tap_menu.open(name)

    def resize(self,event):
        if event.widget==self.root:
            self.tap_menu.dismiss()

    def stop(self):
        self.reconnect_requested=False
        self.reader.stop()

    def reconnect(self):
        self.reader.stop()
        self.reconnect_requested=True
        self.notice=""

    def draw(self,rows):
        self.analog_chart.update_data(rows,self.analog[self.primary.get()],secondary=self.analog.get(self.secondary.get()),filtered=False)
        self.temp_chart.update_data(rows,"temperature_c",filtered=False)

    def refresh(self):
        if self.closed:return
        if self.reconnect_requested and (self.reader.thread is None or not self.reader.thread.is_alive()):
            self.reader.start()
            self.reconnect_requested=False
        snap=self.reader.snapshot()
        row=snap["latest"]
        stale=bool(row) and time.monotonic()-row["_sample_at"]>self.reader.config["limits"]["sensor_timeout_seconds"]
        fresh=snap["state"]=="LIVE" and not stale
        for key,widget in self.values.items():
            value=row.get(key) if row and fresh else None
            text=(f"{value:.4f}" if value is not None else "--")+" "+SIGNALS[key][1]
            if widget.cget("text")!=text:widget.configure(text=text)
        warnings="; ".join(filter(None,(snap["error"],row.get("temperature_error","") if row else "",row.get("input_warning","") if row else "")))
        state="STALE" if stale and snap["state"]=="LIVE" else snap["state"]
        text=f"{state} · {warnings or 'MCC inputs only; motor output is not initialized.'}"
        if self.notice:text+=" · "+self.notice
        if self.status.cget("text")!=text:self.status.configure(text=text)
        if time.monotonic()>=self.next_chart:
            self.draw(snap["rows"])
            self.next_chart=time.monotonic()+.5
        self.after_id=self.root.after(200,self.refresh)

    def export_csv(self):
        if not self.reader.snapshot()["rows"]:
            self.notice="No readings to export yet"
            return
        path=filedialog.asksaveasfilename(parent=self.root,title="Export displayed sensor readings",defaultextension=".csv",
                                         initialfile="raw-sensor-readings.csv",filetypes=[("CSV","*.csv")])
        if path:
            try:self.notice=f"Exported {self.reader.export(path)} displayed points"
            except (OSError,ValueError) as exc:self.notice="Export failed: "+str(exc)

    def show_text(self,title,text):
        window=tk.Toplevel(self.root)
        window.title(title)
        window.geometry("850x500")
        box=tk.Text(window,wrap="word",font=self.font,padx=15,pady=15)
        box.pack(fill="both",expand=True)
        box.insert("1.0",text)
        box.configure(state="disabled")
        ttk.Button(window,text="Close",command=window.destroy).pack(pady=8)

    def show_configuration(self):
        self.show_text("Input configuration",f"Build {BUILD}\nConfiguration: {self.config_path}\n\n"
                       "Close the app before editing board addresses, input channels/range or thermocouple type.\n\n"+
                       json.dumps(self.reader.config,indent=2))

    def show_help(self):
        path=self.project_dir/"docs"/"REAL_SENSORS.md"
        self.show_text("Real sensor setup",path.read_text(encoding="utf-8"))

    def toggle_fullscreen(self):
        self.fullscreen=not self.fullscreen
        self.root.attributes("-fullscreen",self.fullscreen)

    def close(self,prompt=True):
        if self.closed:return
        self.closed=True
        self.tap_menu.dismiss()
        self.reader.stop()
        self.root.after_cancel(self.after_id)
        self.root.destroy()

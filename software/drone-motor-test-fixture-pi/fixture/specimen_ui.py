"""Touch-friendly specimen editor and independently reusable component presets."""
import tkinter as tk
from tkinter import ttk
from .charts import THEMES
from .field_help import FIELD_HELP, HoverHelp
from .metadata import GROUPS, validate_metadata
from .presets import default_title, details, group_values


def readonly_text(parent, palette, **kwargs):
    frame = ttk.Frame(parent)
    text = tk.Text(frame, wrap="word", font=("TkDefaultFont", 11), bd=0, padx=10, pady=7,
                   bg=palette["panel"], fg=palette["text"], state="disabled", **kwargs)
    scroll = ttk.Scrollbar(frame, command=text.yview)
    text.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    text.pack(fill="both", expand=True)
    return frame, text


def set_text(widget, value):
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", value)
    widget.configure(state="disabled")


class SpecimenEditor:
    def __init__(self, app, on_accept=None, start=False, meta=None):
        self.app, self.on_accept, self.start, self.meta = app, on_accept, start, meta
        self.dialog = app.dialog("Run details" if start else "Motor, propeller & test details")
        self.dialog.geometry("930x550")
        self.values, self.labels, self.tips, self.previous_buttons = {}, {}, [], {}
        self.book = ttk.Notebook(self.dialog)
        self.book.pack(fill="both", expand=True, padx=12, pady=3)
        source = meta.get("specimen", {}) if meta else app.specimen
        for title, fields in GROUPS.items():
            frame = ttk.Frame(self.book, padding=6)
            self.book.add(frame, text=title)
            for col in (1, 3):
                frame.columnconfigure(col, weight=1)
            for i, (key, label, _, unit) in enumerate(fields):
                row, column = i//2, (i%2)*2
                field_label = ttk.Label(frame, text=label+(" ("+unit+")" if unit else ""),
                                        font=(app.font_family, 12 if app.touch.get() else 11), cursor="hand2", padding=(0, 6))
                field_label.grid(row=row, column=column, sticky="w", padx=(0, 6), pady=2)
                field_label.bind("<Button-1>", lambda e, key=key:self.explain(key))
                self.labels[key] = field_label
                self.tips.append(HoverHelp(field_label, FIELD_HELP[key], lambda:THEMES[app.theme.get()]))
                variable = tk.StringVar(value="" if source.get(key) is None else str(source[key]))
                self.values[key] = variable
                entry = ttk.Entry(frame, textvariable=variable, width=15, style="Ramp.TEntry",
                                  font=(app.font_family, 13 if app.touch.get() else 12))
                entry.grid(row=row, column=column+1, sticky="ew", padx=(0, 10), pady=4)
                entry.bind("<FocusIn>", lambda e, key=key:self.explain(key))
            tools = ttk.Frame(frame)
            tools.grid(row=(len(fields)+1)//2, column=0, columnspan=4, sticky="sew", pady=(8, 0))
            button = ttk.Button(tools, text="Previous configurations...",
                                command=lambda group=title:self.previous(group))
            button.pack(side="left")
            self.previous_buttons[title] = button
            ttk.Button(tools, text="Save configuration as...",
                       command=lambda group=title:self.save_configuration(group)).pack(side="left", padx=8)
            ttk.Button(tools, text="Clear this tab",
                       command=lambda group=title:self.load_group(group, {})).pack(side="right")
        self.help_box = ttk.LabelFrame(self.dialog, text="Field help", padding=0)
        self.help_box.pack(fill="x", padx=18, pady=(0, 4))
        help_frame, self.help_text = readonly_text(self.help_box, THEMES[app.theme.get()], height=3)
        help_frame.pack(fill="x")
        self.message("Select an entry or tap its label to see what it means and where to find the value. Leave unknown values blank.")
        self.book.bind("<<NotebookTabChanged>>", self.group_help)
        ttk.Label(self.dialog, text="Identify both motor and propeller, or Save As after testing. Unidentified, unsaved runs expire after 3 days.",
                  wraplength=880, font=(app.font_family, 11)).pack(fill="x", padx=18, pady=(0, 4))
        self.error = ttk.Label(self.dialog, text="", foreground="#c04736", wraplength=880,
                               font=(app.font_family, 11))
        self.error.pack(fill="x", padx=18)
        actions = ttk.Frame(self.dialog, padding=(16, 4))
        actions.pack(fill="x")
        ttk.Button(actions, text="Cancel", command=self.dialog.destroy).pack(side="right", padx=(8, 0))
        self.commit_button = ttk.Button(actions, text="Start test with these details" if start else "Save details",
                                       command=self.commit, style="Accent.TButton")
        self.commit_button.pack(side="right")

    def message(self, text, title="Field help"):
        self.help_box.configure(text=title)
        set_text(self.help_text, text)

    def group_help(self, _=None):
        group = self.book.tab(self.book.select(), "text")
        self.message("Select an entry or tap its label for an explanation. Previous configurations loads only this tab; review its values before applying.",
                     "Field help — "+group)

    def explain(self, key):
        label = next(item[1] for fields in GROUPS.values() for item in fields if item[0] == key)
        self.message(FIELD_HELP[key], "Field help — "+label)

    def load_group(self, group, data):
        # Replace every field, including unknowns, only within the chosen tab.
        for key, _, _, _ in GROUPS[group]:
            value = data.get(key)
            self.values[key].set("" if value is None else str(value))
        self.message("Loaded "+group+". Review these values before saving or starting."
                     + (" Recheck the battery, ambient measurements and notes for this run." if group == "ESC & conditions" else ""))

    def previous(self, group):
        try:
            options = self.app.presets.options(group, self.app.library.completed())
            self.picker = PresetPicker(self, group, options)
        except (ValueError, OSError) as exc:
            self.error.configure(text=str(exc))

    def save_configuration(self, group):
        try:
            data = group_values(group, {k:v.get() for k,v in self.values.items()})
            if not any(v is not None for v in data.values()):
                raise ValueError("Enter at least one specification on this tab first.")
        except ValueError as exc:
            self.error.configure(text=str(exc))
            return
        child = self.app.dialog("Save "+group+" configuration", parent=self.dialog)
        child.geometry("680x235")
        ttk.Label(child, text="Give this configuration a name you will recognise in the list.",
                  wraplength=630).pack(fill="x", padx=18, pady=(16, 8))
        name = tk.StringVar(value=default_title(group, data))
        entry = ttk.Entry(child, textvariable=name, style="Ramp.TEntry", font=(self.app.font_family, 13))
        entry.pack(fill="x", padx=18)
        entry.focus_set()
        entry.selection_range(0, "end")
        error = ttk.Label(child, text="", wraplength=630, foreground="#c04736")
        error.pack(fill="x", padx=18, pady=8)
        actions = ttk.Frame(child, padding=(18, 8))
        actions.pack(side="bottom", fill="x")
        def save():
            try:
                self.app.presets.save(group, data, name.get())
                child.destroy()
                self.error.configure(text="")
                self.message("Saved configuration: "+name.get()+". It is available in Previous configurations, including after restarting.")
            except (ValueError, OSError) as exc:
                error.configure(text=str(exc))
        ttk.Button(actions, text="Cancel", command=child.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(actions, text="Save configuration", command=save, style="Accent.TButton").pack(side="right")
        self.save_dialog, self.save_name, self.save_commit = child, name, save

    def commit(self):
        if not self.app.require_idle(allow_fault=not self.start):
            self.error.configure(text="Stop the test before applying details.")
            return
        try:
            result = validate_metadata({k:v.get() for k,v in self.values.items()})
            self.app.presets.remember(result)
            if self.meta:
                self.app.library.update(self.meta["id"], specimen=result)
                self.app.refresh_runs()
            else:
                self.app.specimen = result
                self.app.update_specimen_summary()
                self.app.save_preferences()
            self.dialog.destroy()
            if self.on_accept:
                self.on_accept()
        except (ValueError, OSError) as exc:
            self.error.configure(text=str(exc))


class PresetPicker:
    def __init__(self, editor, group, options):
        self.editor, self.group, self.options = editor, group, options
        self.selected = None
        self.dialog = editor.app.dialog("Previous configurations — "+group, parent=editor.dialog)
        self.dialog.geometry("930x520")
        self.dialog.rowconfigure(1, weight=1)
        self.dialog.columnconfigure(0, weight=1)
        searchbar = ttk.Frame(self.dialog, padding=(14, 10))
        searchbar.grid(row=0, column=0, sticky="ew")
        ttk.Label(searchbar, text="Search "+group).pack(side="left", padx=(0, 10))
        self.search = tk.StringVar()
        ttk.Entry(searchbar, textvariable=self.search, style="Ramp.TEntry", font=(editor.app.font_family, 13)).pack(side="left", fill="x", expand=True)
        body = ttk.Frame(self.dialog, padding=(14, 0))
        body.grid(row=1, column=0, sticky="nsew")
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=4)
        body.columnconfigure(1, weight=5)
        listing = ttk.Frame(body)
        listing.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self.tree = ttk.Treeview(listing, columns=("title",), show="headings", selectmode="browse", height=7)
        self.tree.heading("title", text="Configuration name")
        self.tree.column("title", width=340, minwidth=160)
        scroll = ttk.Scrollbar(listing, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        preview_frame, self.preview = readonly_text(body, THEMES[editor.app.theme.get()], height=12, width=44)
        preview_frame.grid(row=0, column=1, sticky="nsew")
        self.count = ttk.Label(self.dialog, text="", font=(editor.app.font_family, 11))
        self.count.grid(row=2, column=0, sticky="w", padx=16, pady=(7, 0))
        ttk.Label(self.dialog, text="Select a name to check all details, then apply it. Only the "+group+" tab will change.",
                  wraplength=890, font=(editor.app.font_family, 11)).grid(row=3, column=0, sticky="w", padx=16, pady=5)
        actions = ttk.Frame(self.dialog, padding=(14, 8))
        actions.grid(row=4, column=0, sticky="ew")
        ttk.Button(actions, text="Cancel", command=self.dialog.destroy).pack(side="right", padx=(8, 0))
        self.use_button = ttk.Button(actions, text="Use selected configuration", command=self.use,
                                    state="disabled", style="Accent.TButton")
        self.use_button.pack(side="right")
        self.tree.bind("<<TreeviewSelect>>", self.select)
        self.search.trace_add("write", lambda *_:self.populate())
        self.populate()

    def populate(self):
        self.selected = None
        self.use_button.configure(state="disabled")
        self.tree.delete(*self.tree.get_children())
        query = self.search.get().strip().casefold()
        self.visible = [item for item in self.options if query in
                        (item["title"]+" "+details(self.group, item["values"])).casefold()]
        for i, item in enumerate(self.visible):
            self.tree.insert("", "end", iid=str(i), values=(item["title"],))
        self.count.configure(text=f"{len(self.visible)} configuration(s)")
        set_text(self.preview, "Select a configuration to preview its details." if self.visible else
                 "No matching configurations.\n\nEnter details on this tab and choose Save configuration as, Save details, or start a test. Existing completed runs are also included here.")

    def select(self, _=None):
        selected = self.tree.selection()
        if not selected:
            return
        self.selected = self.visible[int(selected[0])]
        set_text(self.preview, self.selected["title"]+"\n"+self.selected["source"]+"\n\n"+
                 details(self.group, self.selected["values"]))
        self.use_button.configure(state="normal")

    def use(self):
        if self.selected is not None:
            self.editor.load_group(self.group, self.selected["values"])
            self.dialog.destroy()

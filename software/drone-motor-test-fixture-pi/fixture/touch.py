"""Pointer-coordinate taps: no hover event or native popup loop is required."""
import tkinter as tk
from tkinter import ttk
class NativeTouch:
    def apply(self, widget):
        pass

    def status(self, widget):
        return "Native desktop touch"



class TouchInput:
    def __init__(self, root, stop_button):
        self.root, self.stop_button = root, stop_button
        self.pressed = None
        self.windows_touch = NativeTouch()
        self.tag = "FixtureTap"
        root.bind_class(self.tag, "<ButtonPress-1>", self.press)
        root.bind_class(self.tag, "<ButtonRelease-1>", self.release)
        root.bind_all("<Map>", lambda e: self.attach(e.widget), add="+")
        self.walk(root)

    def walk(self, widget):
        self.attach(widget)
        for child in widget.winfo_children():
            self.walk(child)

    def attach(self, widget):
        if isinstance(widget, (ttk.Button, ttk.Checkbutton, ttk.Radiobutton, tk.Scale)):
            self.windows_touch.apply(widget)
        if isinstance(widget, (ttk.Button, ttk.Checkbutton, ttk.Radiobutton)):
            tags = widget.bindtags()
            if self.tag not in tags:
                widget.bindtags((self.tag, *tags))

    def press(self, event):
        widget = event.widget
        self.pressed = None
        if widget.instate(["disabled"]):
            return "break"
        widget.focus_set()
        if widget is self.stop_button:
            widget.invoke()  # STOP acts on contact, without waiting for finger-up.
        else:
            self.pressed = widget
            widget.state(["pressed"])
        return "break"

    def release(self, event):
        widget, pressed = event.widget, self.pressed
        self.pressed = None
        widget.state(["!pressed"])
        if (pressed is widget and not widget.instate(["disabled"])
                and 0 <= event.x < widget.winfo_width()
                and 0 <= event.y < widget.winfo_height()):
            widget.invoke()
        return "break"


class DragScale:
    def __init__(self, scale, session, changed=None):
        self.scale, self.session = scale, session
        self.changed = changed
        self.token = None
        self.offset = 0
        scale.bind("<ButtonPress-1>", self.press)
        scale.bind("<B1-Motion>", self.move)
        scale.bind("<ButtonRelease-1>", self.release)

    def cancel(self):
        self.token = None

    def press(self, event):
        # Tk changes normal to active when the pointer highlights the thumb.
        # Both are enabled; only disabled must reject a new gesture.
        self.token = self.session() if str(self.scale.cget("state")) != "disabled" else None
        self.offset = (event.x - self.scale.coords()[0]
                       if self.scale.identify(event.x, event.y) == "slider" else 0)
        return self.move(event)

    def move(self, event):
        if (self.token is not None and self.token == self.session()
                and str(self.scale.cget("state")) != "disabled"):
            value=self.scale.tk.call(str(self.scale),"get",round(event.x-self.offset),event.y)
            self.scale.set(float(value))
            if self.changed is not None:
                self.changed(self.scale.get())
        return "break"

    def release(self, event):
        self.move(event)
        self.cancel()
        return "break"


class TapMenu:
    """An in-window dropdown of ordinary buttons, using tk.Menu as the action model."""
    def __init__(self, app):
        self.app, self.root = app, app.root
        self.panel = None
        self.name = None
        self.buttons = []
        self.stack = []
        self.cache = {}

    def warm(self):
        """Build hidden menus once, before the operator starts interacting."""
        for menu in self.app.menus.values():
            self.build_panel(menu, False)
        # Realize menu geometry and fonts before the operator's first tap.
        # Mapping offscreen performs native widget setup without invoking actions
        # or taking a grab. Do this only during construction, before arming.
        for panel, _, _ in tuple(self.cache.values()):
            panel.place(x=-10000,y=-10000)
        self.root.update_idletasks()
        for panel, _, _ in tuple(self.cache.values()):
            panel.place_forget()

    def hide_panel(self):
        if self.panel is not None:
            self.panel.grab_release()
            self.panel.place_forget()
            self.panel = None

    def open(self, name):
        if self.panel is not None and self.name == name:
            self.dismiss()
            return
        self.dismiss()
        self.name = name
        self.stack = [(name, self.app.menus[name])]
        self.render()

    def dismiss(self):
        self.hide_panel()
        if self.name in self.app.menu_buttons:
            self.app.menu_buttons[self.name].focus_set()
        self.buttons = []
        self.name = None
        self.stack = []

    def render(self):
        self.hide_panel()
        title, menu = self.stack[-1]
        panel, self.buttons, entries = self.build_panel(menu, len(self.stack) > 1)
        self.panel = panel
        for index, button in entries:
            label = self.item_label(menu, index)
            if button.cget("text") != label:
                button.configure(text=label)
            button.state(["disabled" if menu.entrycget(index, "state") == "disabled" else "!disabled"])
        header = self.app.menu_buttons[self.name]
        x = header.winfo_rootx() - self.root.winfo_rootx()
        y = self.app.menu_bar.winfo_height()
        width, height = panel.winfo_reqwidth(), panel.winfo_reqheight()
        x = max(0, min(x, self.root.winfo_width() - width))
        y = max(0, min(y, self.root.winfo_height() - height))
        panel.place(x=x, y=y)
        panel.lift()
        panel.grab_set()  # Local grab; outside taps dismiss without activating controls.
        self.move_focus(0, absolute=True)

    def item_label(self, menu, index):
        kind = menu.type(index)
        label = menu.entrycget(index, "label")
        if kind in ("checkbutton", "radiobutton"):
            value = self.root.getvar(menu.entrycget(index, "variable"))
            selected = menu.entrycget(index, "onvalue" if kind == "checkbutton" else "value")
            label = ("✓  " if str(value) == str(selected) else "    ") + label
        if kind == "cascade":
            label += "  ›"
        accelerator = menu.entrycget(index, "accelerator")
        if accelerator:
            label += "    " + accelerator
        return label

    def build_panel(self, menu, submenu):
        key = str(menu), submenu
        if key in self.cache:
            return self.cache[key]
        panel = ttk.Frame(self.root, padding=5, relief="solid", borderwidth=1)
        buttons, entries = [], []
        def add(text, command):
            button = self.add_button(panel, text, command)
            buttons.append(button)
            return button
        if submenu:
            add("‹ Back", self.back)
        end = menu.index("end")
        for index in range(0 if end is None else end + 1):
            kind = menu.type(index)
            if kind == "separator":
                ttk.Separator(panel).pack(fill="x", pady=4)
                continue
            if kind == "cascade":
                self.build_panel(self.root.nametowidget(menu.entrycget(index, "menu")), True)
            button = add(self.item_label(menu, index), lambda i=index, m=menu: self.select(m, i))
            entries.append((index, button))
            if menu.entrycget(index, "state") == "disabled":
                button.state(["disabled"])
        ttk.Separator(panel).pack(fill="x", pady=4)
        add("Close menu", self.dismiss)
        panel.bind("<ButtonPress-1>", self.outside)
        self.app.touch_input.walk(panel)
        self.cache[key] = panel, buttons, entries
        return self.cache[key]

    def add_button(self, panel, text, command):
        button = ttk.Button(panel, text=text, command=command, style="MenuItem.TButton")
        button.pack(fill="x", pady=1)
        for key, delta in (("<Down>", 1), ("<Tab>", 1), ("<Up>", -1), ("<Shift-Tab>", -1)):
            button.bind(key, lambda e, d=delta: self.move_focus(d))
        button.bind("<Return>", lambda e, b=button: (b.invoke(), "break")[1])
        button.bind("<Escape>", self.escape)
        button.bind("<Left>", lambda e: self.back())
        return button

    def move_focus(self, delta, absolute=False):
        buttons = [b for b in self.buttons if not b.instate(["disabled"])]
        if buttons:
            focused = self.root.focus_get()
            index = buttons.index(focused) if focused in buttons else -1
            buttons[delta if absolute else (index + delta) % len(buttons)].focus_set()
        return "break"

    def select(self, menu, index):
        if menu.type(index) == "cascade":
            submenu = self.root.nametowidget(menu.entrycget(index, "menu"))
            self.stack.append((menu.entrycget(index, "label"), submenu))
            self.render()
        else:
            self.dismiss()  # Release the grab before a command opens a dialog.
            menu.invoke(index)

    def back(self):
        if len(self.stack) > 1:
            self.stack.pop()
            self.render()
        else:
            self.dismiss()
        return "break"

    def escape(self, _=None):
        self.dismiss()
        self.app.stop()
        return "break"

    @staticmethod
    def contains(widget, event):
        x, y = event.x_root - widget.winfo_rootx(), event.y_root - widget.winfo_rooty()
        return 0 <= x < widget.winfo_width() and 0 <= y < widget.winfo_height()

    def outside(self, event):
        if self.contains(self.panel, event):
            return "break"
        if self.contains(self.app.stop_btn, event):
            self.dismiss()
            self.app.stop()
        else:
            name = next((n for n, b in self.app.menu_buttons.items() if self.contains(b, event)), None)
            if name:
                self.open(name)
            else:
                self.dismiss()
        return "break"

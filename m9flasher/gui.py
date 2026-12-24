"""Desktop window: choose the port, the firmware and the picture, press Flash."""

import ctypes
import io
import queue
import threading
import tkinter as tk
import webbrowser
from xml.etree import ElementTree
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageTk

from m9flasher import core, device
from m9flasher.webserver import web_root


# Colours shared with web/style.css
BG, CARD, LINE, TEXT, DIM = "#04050a", "#0c0f1d", "#2b3157", "#e7e9f7", "#969dc2"
ACCENT, INK, BUTTON = "#a99bff", "#0a0720", "#151a31"  # violet, on-violet, slate
SILVER = "#dde3ff"
FONT = ("Segoe UI", 10)
SERIF = "Palatino Linotype"  # used if the font below cannot load
RUNE_FONT = "Cinzel Decorative"


def load_font() -> str:
    """Make the bundled font usable by this program only; nothing is installed.

    Must run before the first widget uses it. Windows only; elsewhere, or if
    loading fails, the serif fallback is used.
    """
    path = web_root() / "fonts" / "CinzelDecorative-Bold.ttf"
    try:
        private = 0x10  # FR_PRIVATE: visible to this process, gone on exit
        if ctypes.windll.gdi32.AddFontResourceExW(str(path), private, 0):
            return RUNE_FONT
    except (AttributeError, OSError):
        pass
    return SERIF


def raven_image(width: int = 90) -> Image.Image:
    """Draw web/raven.svg with Pillow (tkinter cannot read SVG itself).

    Drawn four times too large and then shrunk, which smooths the edges.
    """
    svg = ElementTree.parse(web_root() / "raven.svg").getroot()
    scale = 4 * width / 120
    big = Image.new("RGBA", (int(120 * scale), int(96 * scale)))
    draw = ImageDraw.Draw(big)
    for shape in svg:
        kind = shape.tag.split("}")[-1]
        if kind == "circle":
            x, y, r = (float(shape.get(name)) * scale for name in ("cx", "cy", "r"))
            draw.ellipse((x - r, y - r, x + r, y + r), fill=shape.get("fill"))
            continue
        points = [tuple(float(v) * scale for v in pair.split(","))
                  for pair in shape.get("points").split()]
        if kind == "polygon":
            draw.polygon(points, fill=shape.get("fill"))
            points.append(points[0])
        draw.line(points, fill=shape.get("stroke"), joint="curve",
                  width=round(float(shape.get("stroke-width")) * scale))
    return big.resize((width, width * 96 // 120), Image.Resampling.LANCZOS)


def logo_image(size: int = 60) -> Image.Image:
    """The Runebound Arcana medallion, cut to a circle."""
    logo = Image.open(web_root() / "logo.webp").convert("RGBA").resize(
        (size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    logo.putalpha(mask.resize((size, size), Image.Resampling.LANCZOS))
    return logo


def apply_theme(root: tk.Tk):
    """A dark look. "clam" is the built-in theme that lets us recolour widgets."""
    heading = load_font()
    root.configure(background=BG)
    root.option_add("*TCombobox*Listbox.background", BUTTON)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=BG, foreground=TEXT, font=FONT, bordercolor=LINE,
                    lightcolor=LINE, darkcolor=LINE, focuscolor=ACCENT)
    style.configure("Card.TFrame", background=CARD)
    style.configure("Card.TLabel", background=CARD)
    style.configure("Dim.Card.TLabel", background=CARD, foreground=DIM)
    style.configure("Head.Card.TLabel", background=CARD, font=(heading, 12, "bold"), foreground=SILVER)
    style.configure("Title.TLabel", font=(heading, 21, "bold"), foreground=SILVER)
    style.configure("Sub.TLabel", foreground=DIM)
    style.configure("TButton", background=BUTTON, padding=(12, 6))
    style.map("TButton", background=[("active", LINE)], foreground=[("disabled", DIM)])
    style.configure("Flash.TButton", background=ACCENT, foreground=INK,
                    font=(heading, 15, "bold"), padding=10)
    style.map("Flash.TButton", background=[("disabled", BUTTON), ("active", "#cfc8ff")],
              foreground=[("disabled", DIM)])
    style.configure("Card.TRadiobutton", background=CARD, indicatorbackground=BUTTON)
    style.map("Card.TRadiobutton", background=[("active", CARD)],
              indicatorbackground=[("selected", ACCENT)])
    for name in ("TCombobox", "TEntry"):
        style.configure(name, fieldbackground=BUTTON, background=BUTTON,
                        foreground=TEXT, arrowcolor=TEXT, insertcolor=TEXT, padding=4)
    style.map("TCombobox", fieldbackground=[("readonly", BUTTON)],
              foreground=[("readonly", TEXT)], selectbackground=[("readonly", BUTTON)],
              selectforeground=[("readonly", TEXT)])
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=BUTTON)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Cairn 142 Flasher for M9")
        root.resizable(False, False)
        self.firmware: bytes | None = None
        self.jpeg: bytes | None = None
        self.messages: queue.Queue = queue.Queue()  # worker thread -> window
        self.busy = False

        apply_theme(root)
        frame = ttk.Frame(root, padding=(18, 4))
        frame.grid()

        # The rune font's "1" looks like an "i", so digits use the plain serif.
        def heading_row(parent, style, size, *words):
            row = ttk.Frame(parent, style="Card.TFrame" if "Card" in style else "TFrame")
            for word in words:
                options = {"font": (SERIF, size, "bold")} if word.isdigit() else {}
                ttk.Label(row, text=word, style=style, **options).pack(side="left", padx=(0, 8))
            return row

        header = ttk.Frame(frame)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.logo = ImageTk.PhotoImage(logo_image())  # keep a reference
        ttk.Label(header, image=self.logo).pack()
        titles = ttk.Frame(header)
        titles.pack()
        heading_row(titles, "Title.TLabel", 19, "Cairn", "142", "Flasher").pack()
        ttk.Label(titles, text="Custom boot splash for the ThinkNode M9",
                  style="Sub.TLabel").pack()
        self.raven = ImageTk.PhotoImage(raven_image())
        ttk.Label(header, image=self.raven).place(relx=1.0, rely=1.0, x=-16, anchor="se")
        band = "".join(map(chr, (0x16A0, 0x16A2, 0x16A6, 0x16A8, 0x16B1, 0x16B2, 0x16B7, 0x16B9,
                                 0x16BA, 0x16BE, 0x16C1, 0x16C3, 0x16C7, 0x16C8, 0x16C9, 0x16CA,
                                 0x16CF, 0x16D2, 0x16D6, 0x16D7, 0x16DA, 0x16DC, 0x16DE, 0x16DF)))
        ttk.Label(frame, text="  ".join(band), foreground=ACCENT, anchor="center",
                  font=("Segoe UI Historic", 11)).grid(row=1, column=0, columnspan=2,
                                                       sticky="ew", pady=(0, 4))

        steps = ttk.Frame(frame)
        steps.grid(row=2, column=0, sticky="nsew", padx=(0, 14))
        steps.columnconfigure(0, weight=1)

        def card(title):
            box = ttk.Frame(steps, style="Card.TFrame", padding=(12, 8))
            box.grid(sticky="ew", pady=(0, 8))
            box.columnconfigure(0, weight=1)
            words = title.split("   ")  # "1   Device" -> number, name
            heading_row(box, "Head.Card.TLabel", 12, *words).grid(row=0, pady=(0, 4))
            inner = ttk.Frame(box, style="Card.TFrame")
            inner.grid(row=1)  # no "sticky", so it sits in the middle
            return inner

        box = card("1   Device")
        self.port = ttk.Combobox(box, width=40, state="readonly")
        self.port.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        self.user_port = ""  # set only when the user picks one themselves
        self.port.bind("<<ComboboxSelected>>",
                       lambda _: setattr(self, "user_port", self.port.get()))
        ttk.Button(box, text="Refresh", command=self.refresh).grid(row=1, column=1)

        box = card("2   Picture")
        self.fit = tk.StringVar(value="pad")
        self.image_path: str | None = None
        options = ttk.Frame(box, style="Card.TFrame")
        options.grid(row=1, column=0, sticky="w")
        for value, text in (("pad", "Fit (black bars)"), ("crop", "Fill (crop)")):
            ttk.Radiobutton(options, text=text, value=value, variable=self.fit,
                            command=self.render, style="Card.TRadiobutton").pack(
                                side="left", padx=(0, 10))
        ttk.Button(box, text="Choose...", command=self.pick_image).grid(row=1, column=1)

        box = card("Firmware file (optional)")
        self.firmware_name = ttk.Label(box, text="read from the device", width=34, anchor="center",
                                       style="Dim.Card.TLabel")
        self.firmware_name.grid(row=1, column=0, sticky="w")
        ttk.Button(box, text="Choose...", command=self.pick_firmware).grid(row=1, column=1)

        box = card("Wi-Fi instead of USB")
        self.address = ttk.Entry(box)
        self.address.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        ttk.Button(box, text="Open device page", command=self.open_device).grid(row=1, column=1)
        ttk.Label(box, text="Type the M9's address, then upload a saved .bin there.",
                  style="Dim.Card.TLabel").grid(row=2, column=0, columnspan=2,
                                                pady=(4, 0))

        stage = ttk.Frame(frame, style="Card.TFrame", padding=14)
        stage.grid(row=2, column=1, sticky="nsew", pady=(0, 10))
        # a black bezel the size of the M9's 320 x 240 screen
        bezel = tk.Frame(stage, width=340, height=260, background="#000000",
                         highlightthickness=2, highlightbackground=ACCENT)
        bezel.pack()
        bezel.pack_propagate(False)
        self.preview = tk.Label(bezel, text="Your splash appears here", borderwidth=0,
                                background="#000000", foreground="#5d6390", font=FONT)
        self.preview.pack(expand=True)
        self.actions = []

        def button(text, command, **options):
            widget = ttk.Button(stage, text=text, command=command)
            widget.configure(**options)
            widget.pack(fill="x", pady=(10, 0))
            self.actions.append(widget)

        button("Flash", lambda: self.start(False), style="Flash.TButton")
        button("Test connection", lambda: self.start(True))
        button("Save .bin (for Wi-Fi)...", self.save)
        self.progress = ttk.Progressbar(stage, mode="determinate")
        self.progress.pack(fill="x", pady=(12, 0))

        self.log = tk.Text(frame, width=1, height=3, state="disabled", borderwidth=0,
                           background="#020308", foreground="#c9c2ff", padx=10, pady=8,
                           font=("Consolas", 9), wrap="word")
        self.log.tag_configure("center", justify="center")
        self.log.grid(row=3, column=0, columnspan=2, sticky="ew")

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.poll()

    # -- input ---------------------------------------------------------

    def say(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", "center")
        self.log.see("end")
        self.log.configure(state="disabled")

    def refresh(self):
        ports = device.list_ports()
        values = [f"{name}  -  {text}" for name, text, _ in ports]
        self.port["values"] = values
        # Keep the user's own choice; otherwise pick the first USB port only.
        usb = [value for value, (_, _, is_usb) in zip(values, ports) if is_usb]
        self.port.set(self.user_port if self.user_port in values else (usb or [""])[0])
        if not usb:
            self.say("No USB device found. Plug in the M9 and press Refresh.")

    def pick_firmware(self):
        path = filedialog.askopenfilename(filetypes=[("Firmware", "*.bin")])
        if not path:
            return
        try:
            data = Path(path).read_bytes()
            kind = core.identify(data)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Cannot use this file", str(exc))
            return
        self.firmware = data
        self.firmware_name.configure(text=f"{Path(path).name[-36:]} ({kind})")
        if not self.image_path and kind == "patched":
            self.show(core.extract_jpeg(data))  # show the splash it already has

    def pick_image(self):
        path = filedialog.askopenfilename(
            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp *.gif *.webp")])
        if path:
            self.image_path = path
            self.render()

    def render(self):
        if not self.image_path:
            return
        try:
            self.jpeg, quality = core.encode_jpeg(self.image_path, self.fit.get())
        except Exception as exc:  # Pillow raises many error types
            # Forget the old picture too, so the preview never shows an image
            # that will not be flashed.
            self.jpeg = None
            self.image_path = None
            self.photo = None
            self.preview.configure(image="", text="Your splash appears here")
            if self.firmware and core.identify(self.firmware) == "patched":
                self.show(core.extract_jpeg(self.firmware))
            messagebox.showerror("Cannot use this picture", str(exc))
            return
        self.say(f"Picture ready: {len(self.jpeg)} bytes, quality {quality}.")
        self.show(self.jpeg)

    def show(self, jpeg: bytes):
        self.photo = ImageTk.PhotoImage(Image.open(io.BytesIO(jpeg)))
        self.preview.configure(image=self.photo, text="")

    # -- actions -------------------------------------------------------

    def build(self) -> bytes | None:
        """The exact bytes to flash or save, or None with a message shown."""
        if self.firmware is None:
            messagebox.showinfo("Firmware needed", "Choose a firmware file first.")
            return None
        try:
            if self.jpeg:
                return core.embed_jpeg(self.firmware, self.jpeg)
            if core.identify(self.firmware) == "stock":
                messagebox.showinfo("Picture needed", "Choose a splash picture first.")
                return None
            return self.firmware
        except ValueError as exc:
            messagebox.showerror("Cannot build", str(exc))
            return None

    def save(self):
        data = self.build()
        if data is None:
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".bin", initialfile="cairn142-custom-update.bin")
        if path:
            try:
                Path(path).write_bytes(data)
                self.say(f"Saved {path}")
            except OSError as exc:
                messagebox.showerror("Could not save", str(exc))

    def open_device(self):
        address = self.address.get().strip()
        if address:
            webbrowser.open(address if "://" in address else f"http://{address}")
            self.say("On that page choose Firmware / OTA Update and upload the saved .bin.")

    def start(self, dry_run: bool):
        if self.busy:
            return
        port = self.port.get().split("  -  ")[0]
        if not port:
            messagebox.showinfo("Device needed", "Plug in the M9 and press Refresh.")
            return
        # Without a file, the device's own firmware is the base.
        if self.firmware is None and self.jpeg is None and not dry_run:
            messagebox.showinfo("Picture needed", "Choose a splash picture first.")
            return
        data, jpeg = self.firmware, self.jpeg
        if data is not None and self.build() is None:
            return
        if not dry_run and not messagebox.askyesno(
                "Flash device", f"Write this firmware to the device on {port}?"):
            return
        self.busy = True
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)  # moving bar: esptool gives no steady percentage
        for button in self.actions:
            button.state(["disabled"])
        threading.Thread(target=self.work, args=(port, data, jpeg, dry_run), daemon=True).start()

    def work(self, port, data, jpeg, dry_run):
        """Runs off the window thread so the window stays responsive."""
        try:
            device.flash(port, data, log=self.messages.put, dry_run=dry_run,
                         jpeg=jpeg)
            self.messages.put("Connection test passed." if dry_run else "Flash complete.")
        except Exception as exc:
            self.messages.put(
                f"FAILED: {exc}\nHold BOOT, tap RESET, release BOOT, press Refresh, pick the port again and retry.")
        self.messages.put(None)

    def poll(self):
        while not self.messages.empty():
            message = self.messages.get()
            if message is None:
                self.busy = False
                self.progress.stop()
                self.progress.configure(mode="determinate", value=0)
                for button in self.actions:
                    button.state(["!disabled"])
            else:
                self.say(message)
        self.root.after(100, self.poll)

    def close(self):
        if self.busy and not messagebox.askyesno(
                "Flashing in progress", "Closing now can leave the device unbootable. Close?"):
            return
        self.root.destroy()


def run():
    root = tk.Tk()
    App(root)
    root.mainloop()

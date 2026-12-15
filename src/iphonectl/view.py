"""Viewer window: shows the mirrored screen and turns mouse/keyboard input into actions.

click                 tap
hold (>= 0.5 s)       long press
Ctrl + click          double tap
drag                  swipe
right click           secondary click (AssistiveTouch menu)
mouse wheel           scroll
typing                text (US layout, ASCII only)
Enter/Backspace/Tab/Esc/arrows   same key on the iPhone
"""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from typing import Any

from PIL import ImageTk

from . import config as config_mod
from . import paths
from .client import Client, DaemonError
from .frames import VisionError
from .screen import screenshot

KEYMAP = {
    "Return": "ENTER",
    "KP_Enter": "ENTER",
    "BackSpace": "BACKSPACE",
    "Tab": "TAB",
    "Escape": "ESC",
    "Delete": "DELETE",
    "Up": "UP",
    "Down": "DOWN",
    "Left": "LEFT",
    "Right": "RIGHT",
}
HOLD_S = 0.5
DRAG_PX = 8
CTRL = 0x4


class Viewer:
    def __init__(self, height: int = 900) -> None:
        self.cfg = config_mod.load(warn=False)
        self.W, self.H = self.cfg.screen_w, self.cfg.screen_h
        self.scale = height / self.H  # window pixels per point
        self.cw, self.ch = round(self.W * self.scale), height

        self.root = tk.Tk()
        self.root.title("iPhone")
        self.root.configure(bg="#111")
        bar = tk.Frame(self.root, bg="#111")
        bar.pack(fill="x")
        buttons = (
            ("Home", lambda: self.do("key", name="GUI+H")),
            ("Search", lambda: self.do("key", name="GUI+SPACE")),
            ("Esc", lambda: self.do("key", name="ESC")),
            ("Screenshot", self.save_shot),
        )
        for text, cmd in buttons:
            tk.Button(bar, text=text, command=cmd).pack(side="left", padx=2, pady=2)
        self.status = tk.Label(bar, text="ready", fg="#ccc", bg="#111", anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=6)

        self.canvas = tk.Canvas(
            self.root,
            width=self.cw,
            height=self.ch,
            bg="black",
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.pack()
        self.img_item = self.canvas.create_image(0, 0, anchor="nw")
        self.photo: ImageTk.PhotoImage | None = None
        self.last_mtime = 0.0

        c = self.canvas
        c.bind("<ButtonPress-1>", self.on_press)
        c.bind("<ButtonRelease-1>", self.on_release)
        c.bind("<ButtonRelease-3>", self.on_right)
        c.bind("<MouseWheel>", lambda e: self.do("scroll", n=2 if e.delta > 0 else -2))
        c.bind("<Button-4>", lambda e: self.do("scroll", n=2))
        c.bind("<Button-5>", lambda e: self.do("scroll", n=-2))
        self.root.bind("<KeyPress>", self.on_key)
        self.press: tuple[int, int, float, int] | None = None

        self.text_buf = ""
        self.text_after: str | None = None
        self.jobs: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
        threading.Thread(target=self.worker, daemon=True).start()
        self.refresh()

    # ------------------------------------------------------------ display
    def refresh(self) -> None:
        try:
            m = paths.frame_path().stat().st_mtime
        except FileNotFoundError:
            m = 0.0
            self.set_status("no frames: start the mirror and turn on Screen Mirroring")
        if m and m != self.last_mtime:
            try:
                img = screenshot(self.W, self.H).resize((self.cw, self.ch))
                self.photo = ImageTk.PhotoImage(img)
                self.canvas.itemconfigure(self.img_item, image=self.photo)
                self.last_mtime = m
            except (VisionError, OSError):
                pass  # partly written frame: next round
        self.root.after(30, self.refresh)

    def set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def mark(self, x: float, y: float, color: str = "#ff3b30") -> None:
        r = 10
        item = self.canvas.create_oval(x - r, y - r, x + r, y + r, outline=color, width=3)
        self.root.after(1200, lambda: self.canvas.delete(item))

    def to_points(self, ex: float, ey: float) -> tuple[float, float]:
        return round(ex / self.scale, 1), round(ey / self.scale, 1)

    # ------------------------------------------------------------ mouse
    def on_press(self, e: tk.Event[Any]) -> None:
        self.canvas.focus_set()
        self.press = (e.x, e.y, time.time(), int(e.state))

    def on_release(self, e: tk.Event[Any]) -> None:
        if not self.press:
            return
        x0, y0, t0, state = self.press
        self.press = None
        px, py = self.to_points(x0, y0)
        if abs(e.x - x0) >= DRAG_PX or abs(e.y - y0) >= DRAG_PX:
            self.mark(x0, y0, "#30d158")
            self.mark(e.x, e.y, "#30d158")
            qx, qy = self.to_points(e.x, e.y)
            self.do("swipe", x=px, y=py, dx=qx - px, dy=qy - py)
        elif state & CTRL:
            self.mark(e.x, e.y, "#0a84ff")
            self.do("double_tap", x=px, y=py)
        elif time.time() - t0 >= HOLD_S:
            self.mark(e.x, e.y, "#ff9f0a")
            self.do("long_press", x=px, y=py, ms=None)
        else:
            self.mark(e.x, e.y)
            self.do("tap", x=px, y=py)

    def on_right(self, e: tk.Event[Any]) -> None:
        px, py = self.to_points(e.x, e.y)
        self.mark(e.x, e.y, "#bf5af2")
        self.do("secondary", x=px, y=py)

    # ------------------------------------------------------------ keyboard
    def on_key(self, e: tk.Event[Any]) -> None:
        if e.keysym in KEYMAP:
            self.flush_text()
            self.do("key", name=KEYMAP[e.keysym])
        elif e.char and e.char.isprintable() and not (int(e.state) & CTRL):
            self.text_buf += e.char
            if self.text_after:
                self.root.after_cancel(self.text_after)
            self.text_after = self.root.after(300, self.flush_text)
            self.set_status(f"typing: {self.text_buf}")

    def flush_text(self) -> None:
        if self.text_after:
            self.root.after_cancel(self.text_after)
            self.text_after = None
        if self.text_buf:
            self.do("type", text=self.text_buf)
            self.text_buf = ""

    # ------------------------------------------------------------ actions
    def do(self, op: str, **args: Any) -> None:
        self.jobs.put((op, args))
        n = self.jobs.qsize()
        self.set_status(f"{op} … ({n} queued)" if n > 1 else f"{op} …")

    def worker(self) -> None:
        client = Client()
        while True:
            op, args = self.jobs.get()
            t0 = time.time()
            try:
                r = client.call(op, **args)
                extra = ""
                if isinstance(r, dict) and "error" in r:
                    extra = f", error {r['error']:.0f} pt, {r.get('wiggles', 0)} wiggle(s)"
                msg = f"{op} ok ({time.time() - t0:.2f} s{extra})"
            except DaemonError as e:
                msg = f"{op}: {e}"
            self.root.after(0, self.set_status, msg)

    def save_shot(self) -> None:
        folder = next(
            (d for d in (Path.home() / "Pictures", Path.home() / "Bilder") if d.is_dir()),
            Path.home(),
        )
        path = folder / (time.strftime("%Y%m%d-%H%M%S") + "-iphone.png")
        try:
            screenshot(self.W, self.H).save(path)
            self.set_status(f"saved: {path}")
        except (VisionError, OSError) as e:
            self.set_status(f"screenshot error: {e}")

    def run(self) -> None:
        self.root.mainloop()

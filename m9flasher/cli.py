"""Command line interface. With no arguments it opens the window instead."""

import argparse
import sys
from pathlib import Path

from m9flasher import core


def _build(args) -> bytes:
    """Base firmware, plus a new splash if --image was given."""
    base = Path(args.firmware).read_bytes()
    kind = core.identify(base)
    if args.image is not None:
        jpeg, quality = core.encode_jpeg(args.image, args.fit)
        print(f"Splash: {len(jpeg)}/{core.JPEG_MAX} bytes at quality {quality}")
        return core.embed_jpeg(base, jpeg)
    if kind == "stock":
        raise core.FirmwareError("That is stock firmware; add --image to patch it.")
    return base  # ready-made build, used unchanged


def main(argv: list[str]) -> int:
    if not argv:
        from m9flasher.gui import run
        run()
        return 0

    # A file name the console cannot display must not turn success into a crash.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    parser = argparse.ArgumentParser(prog="m9flasher",
                                     description="Cairn 142 Flasher for M9")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ports", help="list serial ports")
    sub.add_parser("gui", help="open the window")
    web = sub.add_parser("web", help="serve the browser version on this computer")
    web.add_argument("--port", type=int, default=8142)

    for name, text in (("build", "make a patched update.bin"),
                       ("flash", "build if needed, then flash over USB")):
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("firmware", nargs=None if name == "build" else "?",
                         help="stock update.bin or an earlier build"
                              + ("" if name == "build" else " (default: read from the device)"))
        cmd.add_argument("--image", help="picture for the boot splash")
        cmd.add_argument("--fit", choices=("pad", "crop"), default="pad")
        if name == "build":
            cmd.add_argument("--out", required=True)
        else:
            cmd.add_argument("--port", required=True, help="e.g. COM5")
            cmd.add_argument("--baud", type=int, default=921600)
            cmd.add_argument("--dry-run", action="store_true",
                             help="connect and read, but write nothing")
            cmd.add_argument("--yes", action="store_true", help="skip the question")

    args = parser.parse_args(argv)
    try:
        if args.command == "gui":
            from m9flasher.gui import run
            run()
        elif args.command == "web":
            from m9flasher.webserver import serve
            serve(args.port)
        elif args.command == "ports":
            from m9flasher.device import list_ports
            for name, text, _ in list_ports() or [("-", "no serial ports found", False)]:
                print(f"{name}\t{text}")
        elif args.command == "build":
            data = _build(args)
            Path(args.out).write_bytes(data)
            print(f"Wrote {args.out}\nSHA-256 {core.sha256(data)}")
        else:
            from m9flasher.device import flash
            data = Path(args.firmware).read_bytes() if args.firmware is not None else None
            jpeg = None
            if args.image is not None:
                jpeg, quality = core.encode_jpeg(args.image, args.fit)
                print(f"Splash: {len(jpeg)}/{core.JPEG_MAX} bytes at quality {quality}")
            if not (args.yes or args.dry_run):
                if input(f"Flash the device on {args.port}? Type yes: ").strip() != "yes":
                    print("Cancelled.")
                    return 1
            flash(args.port, data, baud=args.baud, dry_run=args.dry_run, jpeg=jpeg)
    except (OSError, ValueError, RuntimeError, OverflowError, EOFError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0

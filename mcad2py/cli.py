"""Command-line interface: ``mcad2py convert file.mcdx`` and ``mcad2py build file.py``."""

from __future__ import annotations

import argparse
import sys
from importlib.metadata import version
from pathlib import Path

from .convert import convert_file

__version__ = version("mcad2py")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mcad2py",
        description="Convert PTC Mathcad Prime (.mcdx) worksheets to Python / Jupyter.",
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    conv = sub.add_parser("convert", help="convert a .mcdx file")
    conv.add_argument("input", type=Path, help="path to the .mcdx file")
    conv.add_argument(
        "-o",
        "--output",
        type=Path,
        help="output file; '-' for stdout. Default: input with .ipynb/.py suffix.",
    )
    conv.add_argument(
        "-f",
        "--format",
        choices=["notebook", "py"],
        help="output format (default: inferred from -o suffix, else notebook).",
    )
    conv.add_argument(
        "--trace-source",
        action="store_true",
        help="annotate each statement with its Mathcad worksheet region id "
        "(and original name, if renamed).",
    )
    conv.add_argument(
        "--no-prints",
        dest="prints",
        action="store_false",
        help="(.py output only) show each inline evaluation as a '# = <expr>' "
        "comment instead of a print(...) call; the script then computes but "
        "shows nothing.",
    )
    conv.add_argument(
        "--no-header-footer",
        dest="include_header_footer",
        action="store_false",
        help="exclude Mathcad header and footer context from the output.",
    )

    bld = sub.add_parser(
        "build",
        help="build a .mcdx from a converted .py file (experimental)",
        description="Build a new Mathcad Prime worksheet from a .py file in the form "
        "'mcad2py convert -f py' writes. Experimental: code outside that form is "
        "refused. The worksheet holds no results until Mathcad Prime calculates it.",
    )
    bld.add_argument("input", type=Path, help="path to the .py file")
    bld.add_argument("-o", "--output", type=Path, required=True, help="the .mcdx file to write")
    bld.add_argument(
        "--force", action="store_true", help="replace the output file if it exists."
    )

    args = parser.parse_args(argv)
    if args.command == "convert":
        return _run_convert(args)
    if args.command == "build":
        return _run_build(args)
    parser.error("unknown command")
    return 2


def _run_convert(args: argparse.Namespace) -> int:
    fmt = args.format or _infer_format(args.output)
    if not args.prints and fmt != "py":
        print(
            "error: --no-prints applies to .py output only "
            "(a notebook shows results through its own cell output)",
            file=sys.stderr,
        )
        return 1
    try:
        result = convert_file(
            args.input,
            fmt=fmt,
            trace_source=args.trace_source,
            include_header_footer=args.include_header_footer,
            prints=args.prints,
        )
    except (OSError, ValueError) as exc:
        # The loader raises these with user-facing messages (missing file, not a
        # zip, no worksheet.xml), so print the message rather than a traceback.
        # OSError (which FileNotFoundError subclasses) also covers the read
        # failures underneath -- a permission problem, a dead network drive --
        # which are equally not the user's bug to debug.
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.output is None:
        suffix = ".ipynb" if fmt == "notebook" else ".py"
        out_path = args.input.with_suffix(suffix)
    elif str(args.output) == "-":
        sys.stdout.write(result)
        return 0
    else:
        out_path = args.output

    out_path.write_text(result, encoding="utf-8")
    print(f"wrote {out_path}")
    return 0


def _run_build(args: argparse.Namespace) -> int:
    # Imported here: it pulls in the whole runtime, which `convert` doesn't need.
    from .build_mcdx import Refused, build_file

    error = None
    if args.input.suffix.lower() != ".py":
        error = f"{args.input} is not a .py file (a notebook cannot be built from)"
    elif args.output.suffix.lower() != ".mcdx":
        error = f"the output must be a .mcdx file, not {args.output}"
    if error is None:
        try:
            count = build_file(args.input, args.output, force=args.force)
        except FileExistsError:
            # The likeliest name is the worksheet the .py was converted from.
            error = f"{args.output} exists; use --force to replace it"
        except (OSError, UnicodeDecodeError, Refused) as exc:
            error = str(exc)
    if error is not None:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"wrote {args.output} ({count} regions); open it in Mathcad Prime to calculate it")
    return 0


def _infer_format(output: Path | None) -> str:
    if output is not None and output.suffix == ".py":
        return "py"
    return "notebook"


if __name__ == "__main__":
    raise SystemExit(main())

"""Command-line entry points for the intermediate model."""

import argparse
import sys
from pathlib import Path

from .etabs import EtabsExportError, export_etabs
from .model import load_model


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate, preview or export an Arch2Struct intermediate model.")
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="Check a model against the schema and geometry rules.")
    validate.add_argument("model", type=Path)
    preview = commands.add_parser("preview", help="Open a 3D preview or save it as an image.")
    preview.add_argument("model", type=Path)
    preview.add_argument("-o", "--output", type=Path, help="Save the preview instead of opening a window.")
    export = commands.add_parser("export-etabs", help="Create a new native ETABS 21 frame model.")
    export.add_argument("model", type=Path)
    export.add_argument("output", type=Path)
    export.add_argument("--catalog-material", nargs=4, action="append", default=[],
                        metavar=("NAME", "REGION", "STANDARD", "GRADE"))
    args = parser.parse_args(argv)

    try:
        model = load_model(args.model)
        if args.command == "validate":
            print(f"Valid model: {args.model}")
        elif args.command == "preview":
            _preview(model, args.model, args.output)
        else:
            catalog = {name: details for name, *details in args.catalog_material}
            output = export_etabs(model, args.output, catalog_materials=catalog)
            print(f"Saved ETABS model: {output}")
    except (OSError, ValueError, RecursionError, EtabsExportError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def _preview(model, source, output):
    if output is not None:
        if source.resolve() == output.resolve():
            raise ValueError("Preview output must differ from the model input file.")
        if not output.suffix:
            raise ValueError("Preview output needs an image extension, for example .png.")
        import matplotlib

        matplotlib.use("Agg")

    from matplotlib import pyplot as plt

    from .preview import create_preview

    figure = create_preview(model)
    try:
        if output is None:
            plt.show()
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            figure.savefig(output, dpi=180)
            print(f"Saved preview: {output}")
    finally:
        plt.close(figure)


if __name__ == "__main__":
    raise SystemExit(main())

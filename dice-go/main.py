"""Official NanoKVM launcher entry for Dice."""

import sys

import appbase


@appbase.app()
def main(ctx: appbase.AppContext) -> None:
    """Runs the touchscreen and releases its connection on SDK exit."""
    sys.dont_write_bytecode = True
    from shared import early

    early.begin(__file__, "dice-go")
    from dice.screen import Panel

    panel = Panel(ctx)
    try:
        ctx.run(panel.draw, fps=16, on_tap=panel.tap)
    finally:
        panel.close()


if __name__ == "__main__":
    main()

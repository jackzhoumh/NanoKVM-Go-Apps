"""Official NanoKVM launcher entry for Voice Record."""

import sys

import appbase


@appbase.app()
def main(ctx: appbase.AppContext) -> None:
    """Runs the touchscreen without acquiring ownership of the recorder."""
    sys.dont_write_bytecode = True
    from shared import early

    early.begin(__file__, "voice-record")
    from voice.screen import Panel

    panel = Panel(ctx)
    try:
        ctx.run(panel.draw, fps=6, on_tap=panel.tap)
    finally:
        panel.close()


if __name__ == "__main__":
    main()

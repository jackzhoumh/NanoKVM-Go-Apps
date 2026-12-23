"""Official NanoKVM Apps entry point."""

import sys

import appbase


@appbase.app()
def main(ctx: appbase.AppContext) -> None:
    """Runs the six FPS foreground UI and releases only its own resources."""
    sys.dont_write_bytecode = True
    from modules.screen import Screen

    screen = Screen(ctx)
    try:
        ctx.run(screen.tick, fps=6, on_tap=screen.tap, on_swipe=screen.swipe)
    finally:
        screen.close()


if __name__ == "__main__":
    main()

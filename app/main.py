"""Application entry point for the existing Minecraft interfaces."""

import sys


def main() -> None:
    """Start the desktop interface for ``gui``, otherwise start the CLI."""
    if sys.argv[1:2] == ["gui"]:
        from minecraft_server_agent.interfaces.desktop import main as desktop_main

        desktop_main(sys.argv[2:])
    else:
        from minecraft_server_agent.interfaces.cli import main as cli_main

        cli_main()


if __name__ == "__main__":
    main()

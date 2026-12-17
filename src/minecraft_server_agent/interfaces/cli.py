"""Trusted console, local command session and unattended bot service."""

import sys
import threading

from app.agent.runtime import resolve_engine
from app.tools.dispatcher import OperationError
from ..application.commands import CommandSession, approval_text
from ..application.controller import MinecraftController
from .options import options, settings, start_api


def main() -> None:
    """Preserve the stdin console when no management interface is requested."""
    parser = options("Start and manage a Minecraft Java server")
    parser.add_argument("--manage", action="store_true", help="Interactive commands; start with /start")
    parser.add_argument("--headless", action="store_true", help="Run only the local API (requires --port)")
    args = parser.parse_args()
    if args.headless and args.port is None:
        parser.error("--headless requires --port")
    try:
        jar, source, client = settings(args)
        if client:
            resolve_engine(args.engine)
        controller = MinecraftController(
            jar, args.java, args.memory, lambda line: print(line, flush=True)
        )
        api = start_api(controller, args.port, args.allow_control)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    if args.api_config or args.manage or api:
        def confirm(name: str, arguments: dict) -> bool:
            print("\n" + approval_text(name, arguments))
            return input("确认操作？[y/N] ").strip().lower() == "y"

        session = CommandSession(controller, confirm, source, client, engine=args.engine)
        if api:
            print(f"API http://127.0.0.1:{api.port}/v1/  control={args.allow_control}", flush=True)
        try:
            if args.headless:
                while not api.closed.wait(1):
                    pass
                return
            print("管理就绪。输入 /help 查看指令，quit 退出并正常停服。")
            while True:
                try:
                    user_text = input("you> ").strip()
                except EOFError:
                    break
                if user_text.lower() in {"quit", "exit"}:
                    break
                if not user_text:
                    continue
                try:
                    print(f"agent> {session.execute(user_text)}")
                except (RuntimeError, ValueError, TimeoutError) as exc:
                    print(f"agent error> {exc}")
        except KeyboardInterrupt:
            print("\nExiting agent.")
        finally:
            if api:
                api.close()
            if controller.status()["state"] == "running":
                print(controller.stop())
        return

    try:
        controller.launch()
    except (OSError, OperationError) as exc:
        parser.exit(1, f"Could not start server: {exc}\n")

    def read_commands() -> None:
        stop_sent = False
        try:
            for line in sys.stdin:
                command = line.strip()
                if not command:
                    continue
                try:
                    controller.send_command(command)
                except ValueError as exc:
                    print(f"Command rejected: {exc}", file=sys.stderr, flush=True)
                    continue
                except (RuntimeError, OSError):
                    return
                if command.lower() == "stop":
                    stop_sent = True
                    return
        finally:
            if not stop_sent:
                controller.request_stop()

    threading.Thread(target=read_commands, daemon=True).start()
    try:
        code = controller.wait()
    except KeyboardInterrupt:
        print("\nStopping server...", flush=True)
        controller.request_stop()
        code = controller.wait()
    sys.exit(code)

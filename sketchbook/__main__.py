from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import socket
import sys
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from .errors import AppError

from .store import canonical


def default_root() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    return base / "PredictiveSketchbook"


class WorkspaceLock:
    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        self.file = (root / "host.lock").open("a+b")
        self.file.seek(0)
        self.file.write(b"0")
        self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise SystemExit("This workspace is already open. Use that window or choose a different --data-dir.")

    def close(self) -> None:
        self.file.close()


def resolve_local_target(port: int, ready_file: Path | None,
                         expected_workspace_id: str | None) -> tuple[int, str | None]:
    """A ready-file is a locator; the live bootstrap must confirm workspace identity."""
    if expected_workspace_id is not None and not re.fullmatch(r"[0-9a-f]{32}", expected_workspace_id):
        raise AppError("Expected workspace identity must be 32 lowercase hexadecimal characters.")
    if ready_file is None:
        return port, expected_workspace_id
    try:
        if ready_file.stat().st_size > 4096:
            raise ValueError("Oversize record")
        record = json.loads(ready_file.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or set(record) != {"url", "pid", "workspace_id"}:
            raise ValueError("Unexpected ready record shape")
        if type(record["pid"]) is not int or record["pid"] <= 0:
            raise ValueError("Invalid ready record PID")
        workspace_id = record["workspace_id"]
        if not isinstance(workspace_id, str) or not re.fullmatch(r"[0-9a-f]{32}", workspace_id):
            raise ValueError("Missing or invalid workspace identity")
        url = urlsplit(record["url"])
        if (url.scheme != "http" or url.hostname != "127.0.0.1" or url.username is not None
                or url.password is not None or url.path or url.query or url.fragment
                or not 1024 <= url.port <= 65535
                or url.netloc != f"127.0.0.1:{url.port}"):
            raise ValueError("Invalid loopback origin")
    except (OSError, ValueError, TypeError, AttributeError):
        raise AppError("Ready file is missing or invalid. Start the intended Sketchbook workspace.") from None
    if expected_workspace_id is not None and expected_workspace_id != workspace_id:
        raise AppError("Ready file points at a different workspace. No changes were made.",
                       "workspace_mismatch", 409)
    return url.port, workspace_id


def remove_ready_file_if_owned(path: Path | None, record: dict | None) -> None:
    """Do not remove another host's readiness record during shutdown."""
    if path is None or record is None:
        return
    try:
        if path.stat().st_size > 4096:
            return
        if json.loads(path.read_text(encoding="utf-8")) == record:
            path.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Predictive Sketchbook local host and asset utilities")
    parser.add_argument("command", nargs="?", choices=["serve", "validate-package", "inspect-project", "request", "candidate", "direct", "integration-manifest", "integration-schema"], default="serve")
    parser.add_argument("file", nargs="?")
    parser.add_argument("media", nargs="?")
    parser.add_argument("--data-dir", type=Path, default=default_root())
    parser.add_argument("--port", type=int, default=3178)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--ready-file", type=Path)
    parser.add_argument("--submit", action="store_true", help="Submit a reviewed declarative work order; otherwise preview only")
    parser.add_argument("--acknowledge-external-processing", action="store_true")
    parser.add_argument("--expect-workspace-id", help="Assert the exact persistent local workspace identity")
    parser.add_argument(
        "--candidate-source",
        choices=["user-import", "assistant-generated", "external-generated", "local-generated"],
        default="user-import",
    )
    args = parser.parse_args()
    if args.command == "integration-manifest":
        from .integration import PackagedIdentityError, integration_manifest
        try:
            manifest = integration_manifest()
        except PackagedIdentityError as error:
            raise SystemExit(str(error)) from None
        print(json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
        return
    if args.command == "integration-schema":
        from .integration import integration_schema
        print(json.dumps(integration_schema(), sort_keys=True, separators=(",", ":"), ensure_ascii=False))
        return
    if args.command == "request":
        from .workorders import execute_asset_request
        if not args.file:
            parser.error("Provide an asset-request JSON file.")
        if args.submit or args.acknowledge_external_processing:
            parser.error("asset-request/v1 plans creative intent only; choose an execution backend separately.")
        try:
            port, workspace_id = resolve_local_target(args.port, args.ready_file, args.expect_workspace_id)
            print(canonical(execute_asset_request(Path(args.file), port, workspace_id)))
        except AppError as error:
            raise SystemExit(str(error)) from None
        return
    if args.command == "candidate":
        from .workorders import execute_asset_candidate
        if not args.file or not args.media:
            parser.error("Provide an asset-request JSON file and candidate image file.")
        if args.submit or args.acknowledge_external_processing:
            parser.error("Candidate ingestion never submits provider work.")
        try:
            port, workspace_id = resolve_local_target(args.port, args.ready_file, args.expect_workspace_id)
            print(canonical(execute_asset_candidate(
                Path(args.file), Path(args.media), port, args.candidate_source, workspace_id
            )))
        except (AppError, OSError) as error:
            raise SystemExit(str(error)) from None
        return
    if args.command == "direct":
        from .workorders import execute_workorder
        if not args.file:
            parser.error("Provide a work-order JSON file.")
        try:
            port, workspace_id = resolve_local_target(args.port, args.ready_file, args.expect_workspace_id)
            print(canonical(execute_workorder(
                Path(args.file), port, args.submit, args.acknowledge_external_processing, workspace_id
            )))
        except AppError as error:
            raise SystemExit(str(error)) from None
        return
    if args.command == "validate-package":
        from .packages import assess_package
        if not args.file:
            parser.error("Provide a .sketchasset file.")
        manifest, readiness = assess_package(Path(args.file).read_bytes())
        print(canonical({"valid": True, "manifest": manifest, "readiness": readiness}))
        return
    if args.command == "inspect-project":
        from .store import ProjectStore
        if not args.file:
            parser.error("Provide a .pskb file.")
        path = Path(args.file)
        ProjectStore.validate_import(path)
        print(canonical(ProjectStore(path).metadata()))
        return
    if args.port != 0 and not 1024 <= args.port <= 65535:
        parser.error("Choose port 0 (automatic) or 1024–65535.")
    from .api import create_app
    import uvicorn
    lock = WorkspaceLock(args.data_dir)
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    owned_ready_record: dict | None = None
    try:
        listener.bind(("127.0.0.1", args.port))
        listener.listen(128)
        actual_port = listener.getsockname()[1]
        web_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "web"
        app = create_app(args.data_dir, web_root, actual_port)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=actual_port, log_level="warning", access_log=False))

        async def serve() -> None:
            nonlocal owned_ready_record
            task = asyncio.create_task(server.serve(sockets=[listener]))
            for _ in range(400):
                if server.started or task.done():
                    break
                await asyncio.sleep(0.025)
            if not server.started:
                await task
                return
            url = f"http://127.0.0.1:{actual_port}"
            print(f"Predictive Sketchbook: {url}", flush=True)
            if args.ready_file:
                args.ready_file.parent.mkdir(parents=True, exist_ok=True)
                staged = args.ready_file.with_suffix(".tmp")
                owned_ready_record = {"url": url, "pid": os.getpid(),
                                      "workspace_id": app.state.workspace.authority_id}
                staged.write_text(json.dumps(owned_ready_record), encoding="utf-8")
                os.replace(staged, args.ready_file)
            if args.open:
                webbrowser.open(url)
            await task
        asyncio.run(serve())
    finally:
        listener.close()
        lock.close()
        remove_ready_file_if_owned(args.ready_file, owned_ready_record)


if __name__ == "__main__":
    main()

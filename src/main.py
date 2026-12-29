"""Rocko Model Arena • Tier 1 host entrypoint."""
import argparse
import json
from pathlib import Path
import sys

if __package__:
    from .tools import TOOLS, dispatch_tool as handle_tool, encode, error
else:
    from tools import TOOLS, dispatch_tool as handle_tool, encode, error

MAX_HOST_RESULT_BYTES = 36000
MAX_STDIN_BYTES = 4 * 1024 * 1024


def invoke(tool, arguments=None, context=None, *, data_dir=None, default_actor=None):
    context = context or {}
    if data_dir is None:
        if context.get("data_dir"):
            data_dir = Path(context["data_dir"])
        elif context.get("db_path"):
            data_dir = Path(context["db_path"]).parent
    return handle_tool(tool, arguments, data_dir=data_dir, read_only=context.get("read_only", False))


def _handle_envelope(obj, default_data_dir=None):
    if not isinstance(obj, dict):
        return error("request.invalid", "Expected an object.")
    args = obj.get("arguments", obj.get("input", obj.get("args", {})))
    directory = default_data_dir if default_data_dir is not None else obj.get("data_dir")
    rid = obj.get("request_id")
    if isinstance(rid, str) and len(encode(rid)) > 1024:
        return error("request.invalid", "Request ID too long.")
    if isinstance(args, dict):
        result = handle_tool(obj.get("tool") or obj.get("name"), args, data_dir=directory)
    else:
        result = error("request.invalid", "Expected an arguments object.")
    return dict(request_id=rid, result=result) if isinstance(rid, str) else result


def emit(result):
    raw = encode(result)
    if len(raw) >= MAX_HOST_RESULT_BYTES:
        raw = encode(error("response.large", "Response exceeds bridge limit."))
    sys.stdout.buffer.write(raw + b"\n")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir")
    parser.add_argument("--tool")
    parser.add_argument("--arguments", default="{}")
    parser.add_argument("--list-tools", action="store_true")
    opts = parser.parse_args(argv)
    if opts.list_tools:
        return emit(dict(ok=True, tools=sorted(TOOLS)))
    raw = opts.arguments.encode() if opts.tool else sys.stdin.buffer.read(MAX_STDIN_BYTES + 1)
    if len(raw) > MAX_STDIN_BYTES:
        return emit(error("request.too_large", "Input exceeds 4 MiB."))
    if not raw.strip():
        return emit(error("request.empty", "Missing JSON."))
    try:
        json.loads(raw)
        lines = [raw]
    except (ValueError, RecursionError):
        lines = [raw] if opts.tool else raw.splitlines()
    for line in lines:
        if line.strip():
            try:
                obj = json.loads(line)
                if opts.tool:
                    obj = dict(tool=opts.tool, arguments=obj)
                emit(_handle_envelope(obj, opts.data_dir))
            except (ValueError, RecursionError):
                emit(error("request.invalid_json", "Invalid JSON."))


if __name__ == "__main__":
    main()

"""Add opt-in SearXNG engines, preserving all other settings. Run in a PyYAML environment."""
import argparse
from pathlib import Path
import sys
import yaml

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "active-chat-preview" if (root / "active-chat-preview").exists() else root))
from studio_collections import ENGINES


def extend(settings, port=None):
    if settings["server"]["bind_address"] != "127.0.0.1":
        raise ValueError("This SearXNG instance must bind only to loopback")
    if port is not None:
        if not 1024 <= port <= 65535:
            raise ValueError("Invalid port")
        settings["server"]["port"] = port
    keep = settings["use_default_settings"]["engines"]["keep_only"]
    engines = settings["engines"]
    current = {item["name"] for item in engines}
    for name in sorted(ENGINES):
        if name not in keep:
            keep.append(name)
        if name not in current:
            engines.append({"name":name, "disabled":True, "timeout":5})
    return settings


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    settings = extend(yaml.safe_load(args.original.read_text(encoding="utf-8")), args.port)
    with args.output.open("x", encoding="utf-8") as f:
        yaml.safe_dump(settings, f, sort_keys=False)

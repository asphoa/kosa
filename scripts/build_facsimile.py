#!/usr/bin/env python3
"""以 ~/Claude/ocr/.venv/bin/python 執行；只讀正本，生成灰階 JPEG 與頁索引。"""
import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from PIL import Image


SITE = Path(__file__).resolve().parents[1]
FILE_PAGE_RE = re.compile(r"<\\?!-- file page (\d+) -->")
PRINTED_PAGE_RE = re.compile(r"<\\?!-- page (.*?) -->")


def released_book(slug):
    """只解析清冊的 BOOKS/RELEASED 語法樹，不 import app 或執行其初始化。"""
    tree = ast.parse((SITE / "app/inventory.py").read_text(encoding="utf-8"))
    assignments = {
        target.id: node.value
        for node in tree.body if isinstance(node, ast.Assign)
        for target in node.targets if isinstance(target, ast.Name)
    }
    released = assignments["RELEASED"]
    books = assignments["BOOKS"]
    if not (isinstance(released, ast.Call)
            and isinstance(released.func, ast.Name) and released.func.id == "frozenset"
            and len(released.args) == 1 and isinstance(released.args[0], ast.Set)
            and isinstance(books, ast.Dict)):
        raise ValueError("inventory.py 結構改變，無法核對放行狀態")
    allowed = {node.id for node in released.args[0].elts if isinstance(node, ast.Name)}
    for key, value in zip(books.keys, books.values):
        if isinstance(key, ast.Constant) and key.value == slug:
            if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                    and value.func.id == "_e" and value.args
                    and isinstance(value.args[0], ast.Name)):
                raise ValueError("inventory.py 書目結構改變，無法核對放行狀態")
            return value.args[0].id in allowed
    return False


def indexed_files(paths, suffix):
    indexed = {}
    for path in paths:
        match = re.fullmatch(r"page_(\d+)" + re.escape(suffix), path.name)
        if match is None or int(match.group(1)) in indexed:
            raise ValueError(f"頁文件名不合法或掃描序號重複：{path.name}")
        indexed[int(match.group(1))] = path
    return indexed


def atomic_write(path, writer):
    """在目標同一目錄寫臨時文件，再原子替換；失敗不留下半個文件。"""
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.",
                                         suffix=".tmp", delete=False) as stream:
            temp_path = Path(stream.name)
            writer(stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def build(args, counts):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.slug):
        raise ValueError("slug 含非法字符")
    if not released_book(args.slug):
        raise ValueError("RESTRICTED 或未明確放行的書不生成摹眞")
    if args.long_edge < 1 or not 1 <= args.quality <= 100:
        raise ValueError("long-edge 必須為正整數；quality 必須在 1–100")

    source_root = args.source_root.expanduser().resolve()
    source = (source_root / args.slug).resolve()
    if not source.is_relative_to(source_root):
        raise ValueError("源書夾越出 source-root")
    root = args.root.expanduser().resolve()
    destination = (root / args.slug).resolve()
    if not destination.is_relative_to(root) or destination.is_relative_to(source_root):
        raise ValueError("輸出不得越出 root，也不得放進 source-root 正本區")

    pages = sorted((source / "pages").glob("*.md"))
    images = sorted((source / "images").glob("*.png"))
    counts["pages_md"], counts["images_png"] = len(pages), len(images)
    complete = source / f"{args.slug}_complete.md"
    markers = [int(n) for n in FILE_PAGE_RE.findall(complete.read_text(encoding="utf-8"))]
    counts["file_page_markers"] = len(markers)
    if not len(pages) == len(images) == len(markers):
        raise ValueError("三個來源數不相等；不寫 page_map.json")
    if not pages:
        raise ValueError("源書沒有頁面；不寫 page_map.json")
    page_files = indexed_files(pages, ".md")
    image_files = indexed_files(images, ".png")
    expected = list(range(1, len(pages) + 1))
    if sorted(page_files) != expected or sorted(image_files) != expected or markers != expected:
        raise ValueError("三個來源的掃描序號不一致、缺頁或順序錯誤；不寫 page_map.json")

    map_path = destination / "page_map.json"
    old = json.loads(map_path.read_text(encoding="utf-8")) if map_path.exists() else {}
    old_pages = {p["scan_index"]: p for p in old.get("pages", [])}
    same_settings = (old.get("slug") == args.slug
                     and old.get("long_edge_px") == args.long_edge
                     and old.get("jpeg_quality") == args.quality)
    destination.mkdir(parents=True, exist_ok=True)
    output_pages = []
    for n in expected:
        png = image_files[n]
        with png.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        image_file = f"page_{n:04d}.jpg"
        jpeg = destination / image_file
        previous = old_pages.get(n, {})
        if (same_settings and previous.get("source_sha256") == digest
                and previous.get("image_file") == image_file
                and jpeg.is_file() and not jpeg.is_symlink()):
            width, height = previous["width"], previous["height"]
            counts["jpeg_skipped"] += 1
        else:
            with Image.open(png) as source_image:
                gray = source_image.convert("L")
                scale = args.long_edge / max(gray.size)
                size = tuple(max(1, round(d * scale)) for d in gray.size)
                with gray:
                    with gray.resize(size, Image.Resampling.LANCZOS) as resized:
                        atomic_write(jpeg, lambda stream: resized.save(
                            stream, format="JPEG", quality=args.quality, optimize=True))
                width, height = size
            counts["jpeg_written"] += 1
        with page_files[n].open(encoding="utf-8") as stream:
            label = PRINTED_PAGE_RE.fullmatch(stream.readline().strip())
        output_pages.append({
            "scan_index": n, "image_file": image_file,
            "source_png": f"images/{png.name}", "source_sha256": digest,
            "width": width, "height": height,
            "printed_label_ocr": label.group(1) if label else "",
            "printed_label_verified": False,
        })
    page_map = {
        "slug": args.slug, "generated_ts": datetime.now(timezone.utc).isoformat(),
        "source_root": str(source_root), "long_edge_px": args.long_edge,
        "jpeg_quality": args.quality, "pages": output_pages,
    }
    payload = (json.dumps(page_map, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    atomic_write(map_path, lambda stream: stream.write(payload))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--source-root", type=Path, default=Path("~/Claude/ocr/06_completed"))
    parser.add_argument("--root", type=Path, default=Path("~/Claude/ocr/07_facsimile"))
    parser.add_argument("--long-edge", type=int, default=1600)
    parser.add_argument("--quality", type=int, default=80)
    args = parser.parse_args()
    counts = dict.fromkeys(("pages_md", "images_png", "file_page_markers",
                           "jpeg_written", "jpeg_skipped"), 0)
    result = 0
    try:
        build(args, counts)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        result = 1
    finally:
        print(json.dumps(counts, ensure_ascii=False))
    return result


if __name__ == "__main__":
    sys.exit(main())

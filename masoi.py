#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Download 29 Werewolf role-card images into /home/container/masoi/roles.

Searches public image indexes (Bing/DuckDuckGo via ddgs), including Pinterest-
indexed results. It does NOT bypass Pinterest login, private boards, or access
controls. Image rights belong to their respective owners.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
from PIL import Image
from io import BytesIO
from ddgs import DDGS

OUTPUT_DIR = Path("/home/container/masoi/roles")
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
)

# Search terms deliberately include card/art keywords and BacBapHi/Pinterest.
# Custom roles use the closest visual/conceptual equivalent where necessary.
ROLES = {
    "dan_lang_thuong": ("Dân Làng Thường", ["villager", "simple villager"]),
    "tien_tri": ("Tiên Tri", ["seer", "fortune teller"]),
    "bao_ve": ("Bảo Vệ", ["guard", "protector"]),
    "phu_thuy": ("Phù Thủy", ["witch"]),
    "tho_san": ("Thợ Săn", ["hunter"]),
    "than_tinh_yeu": ("Thần Tình Yêu", ["love god", "matchmaker"]),
    "gia_lang": ("Già Làng", ["old man", "elder"]),
    "co_be": ("Cô Bé", ["little girl", "little girl werewolf"]),
    "hiep_si_thanh_tich": ("Hiệp Sĩ Thánh Tích", ["holy knight", "knight"]),
    "thay_dong": ("Thầy Đồng", ["medium", "spiritual medium"]),
    "a_than": ("Á Thần", ["demigod", "demi god"]),
    "giao_si": ("Giáo Sĩ", ["priest", "cleric"]),
    "sinh_doi": ("Sinh Đôi", ["twins", "twin villagers"]),
    "nha_sinh_vat_hoc": ("Nhà Sinh Vật Học", ["biologist", "naturalist"]),
    "ma_soi_thuong": ("Ma Sói Thường", ["werewolf", "wolf"]),
    "soi_con": ("Sói Con", ["wolf cub", "little wolf"]),
    "soi_trang": ("Sói Trắng", ["white werewolf", "white wolf"]),
    "soi_dau_dan": ("Sói Đầu Đàn", ["alpha wolf", "alpha werewolf"]),
    "ban_soi": ("Bán Sói", ["half wolf", "lycan"]),
    "soi_tien_tri": ("Sói Tiên Tri", ["seer wolf", "wolf seer"]),
    "soi_quy": ("Sói Quỷ", ["demon wolf", "devil werewolf"]),
    "ke_thoi_sao": ("Kẻ Thổi Sáo", ["piper", "pied piper"]),
    "an_trom": ("Ăn Trộm", ["thief"]),
    "chan_doi_thang_ngoc": ("Chán Đời (Thằng Ngốc)", ["idiot", "village idiot", "fool"]),
    "ke_phan_boi": ("Kẻ Phản Bội", ["traitor", "turncoat"]),
    "ma_ca_rong": ("Ma Cà Rồng", ["vampire"]),
    "cupid": ("Cupid", ["cupid"]),
    "ke_san_duoi": ("Kẻ Săn Đuổi", ["stalker", "predator", "tracker"]),
    "nguoi_hoa_soi": ("Người Hóa Sói", ["lycan", "werewolf"]),
}

def safe_name(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_").lower()

def search_images(ddgs: DDGS, role_name: str, aliases: list[str], limit: int):
    # Search Pinterest-indexed pages first, then broad image indexes.
    queries = []
    for alias in aliases:
        queries.extend([
            f'site:pinterest.com/pin "BacBapHi" "{alias}" werewolf card',
            f'"BacBapHi" "{alias}" ma sói role card',
            f'"{alias}" werewolf game role card illustration',
        ])

    seen = set()
    for query in queries:
        try:
            results = ddgs.images(
                query=query,
                region="wt-wt",
                safesearch="moderate",
                max_results=limit,
                backend="bing,duckduckgo",
                layout="Tall",
            )
        except Exception as exc:
            print(f"    Search warning: {exc}")
            continue

        for item in results:
            image_url = item.get("image")
            if not image_url or image_url in seen:
                continue
            seen.add(image_url)
            yield query, item
        time.sleep(0.6)

def download_candidate(session: requests.Session, item: dict, target: Path):
    url = item.get("image")
    if not url:
        return None
    try:
        response = session.get(url, timeout=(10, 25), stream=True)
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").lower()
        if not content_type.startswith("image/"):
            return None

        data = response.content
        if len(data) < 20_000 or len(data) > 18 * 1024 * 1024:
            return None

        image = Image.open(BytesIO(data))
        image.verify()
        image = Image.open(BytesIO(data)).convert("RGB")
        width, height = image.size

        # The supplied examples are tall trading-card/role-card images.
        ratio = width / height
        if height < 500 or width < 300 or not (0.48 <= ratio <= 0.90):
            return None

        digest = hashlib.sha256(data).hexdigest()
        image.save(target, "JPEG", quality=94, optimize=True)
        return {
            "image_url": url,
            "page_url": item.get("url"),
            "title": item.get("title"),
            "source": item.get("source"),
            "width": width,
            "height": height,
            "sha256": digest,
            "license": "Chưa xác minh - cần kiểm tra quyền sử dụng",
        }
    except Exception:
        return None

def main():
    parser = argparse.ArgumentParser(description="Tải ảnh role Ma Sói từ tìm kiếm ảnh công khai.")
    parser.add_argument("--output", default=str(OUTPUT_DIR), help="Thư mục lưu ảnh")
    parser.add_argument("--limit", type=int, default=12, help="Số kết quả thử cho mỗi truy vấn")
    parser.add_argument("--force", action="store_true", help="Tải lại và ghi đè ảnh đã có")
    args = parser.parse_args()

    out_dir = Path(args.output).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    manifest_path = out_dir / "sources.json"
    manifest = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest = {}

    downloaded_hashes = {
        entry.get("sha256")
        for entry in manifest.values()
        if isinstance(entry, dict) and entry.get("sha256")
    }

    print(f"Output: {out_dir}")
    print(f"Roles: {len(ROLES)}")
    print("Đang tìm ảnh dọc kiểu role card; mỗi ảnh cần được kiểm tra lại bằng mắt.\n")

    try:
        ddgs = DDGS(timeout=15)
    except Exception as exc:
        print(f"Không khởi tạo được DDGS: {exc}")
        sys.exit(1)

    success = 0
    failed = []

    for filename, (role_name, aliases) in ROLES.items():
        target = out_dir / f"{filename}.jpg"
        if target.exists() and not args.force:
            print(f"[SKIP] {role_name}: đã có {target.name}")
            success += 1
            continue

        print(f"[SEARCH] {role_name}")
        saved = False
        for query, item in search_images(ddgs, role_name, aliases, args.limit):
            info = download_candidate(session, item, target)
            if not info:
                continue
            if info["sha256"] in downloaded_hashes:
                target.unlink(missing_ok=True)
                continue

            info.update({
                "role": role_name,
                "search_query": query,
                "filename": target.name,
            })
            manifest[filename] = info
            downloaded_hashes.add(info["sha256"])
            print(f"  [OK] {target.name} ({info['width']}x{info['height']})")
            saved = True
            success += 1
            break

        if not saved:
            print("  [MISS] Không tìm được ảnh phù hợp; không lấy ảnh ngẫu nhiên thay thế.")
            failed.append(role_name)

        # Be gentle with public search and image hosts.
        time.sleep(1.0)

    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n========== KẾT QUẢ ==========")
    print(f"Đã có/tải được: {success}/{len(ROLES)}")
    print(f"Thư mục: {out_dir}")
    print(f"Nguồn ảnh: {manifest_path}")
    if failed:
        print("Chưa tìm được:")
        for role in failed:
            print(f" - {role}")
        print("\nChạy lại sau hoặc tìm thủ công các role còn thiếu.")
    print("\nLưu ý: ảnh tìm được có thể không đúng 100% role và bản quyền chưa được xác minh.")
    print("Hãy mở ảnh kiểm tra trước khi đưa vào bot/phân phối công khai.")

if __name__ == "__main__":
    main()

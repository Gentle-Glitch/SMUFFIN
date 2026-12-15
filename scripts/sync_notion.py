#!/usr/bin/env python3
"""Build the public Projects archive JSON from the Notion ARCHIVE data source."""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import OrderedDict

DATA_SOURCE_ID = "432967ea-44e1-8006-88db-000b06bdf103"
NOTION_VERSION = "2025-09-03"
TOKEN = os.environ.get("NOTION_TOKEN")
if not TOKEN:
    raise SystemExit("NOTION_TOKEN secret is missing")

def api(path, payload=None):
    url = "https://api.notion.com/v1/" + path.lstrip("/")
    headers = {
        "Authorization": "Bearer " + TOKEN,
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }
    request = urllib.request.Request(
        url, data=(json.dumps(payload).encode("utf-8") if payload is not None else None),
        headers=headers, method=("POST" if payload is not None else "GET")
    )
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            if exc.code == 429 or exc.code >= 500:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"Notion API {exc.code}: {body}") from exc
    raise RuntimeError("Notion API retry limit exceeded")

def rich_text(items):
    return "".join(item.get("plain_text", "") for item in (items or []))

def prop_text(prop):
    if not prop:
        return ""
    kind = prop.get("type")
    value = prop.get(kind, [])
    if kind in ("title", "rich_text"):
        return rich_text(value)
    if kind == "select":
        return (value or {}).get("name", "")
    if kind == "multi_select":
        return ", ".join(x.get("name", "") for x in value)
    if kind == "url":
        return value or ""
    if kind == "checkbox":
        return "true" if value else "false"
    return str(value) if value is not None else ""

def prop_list(prop):
    if not prop:
        return []
    kind = prop.get("type")
    value = prop.get(kind, [])
    if kind == "multi_select":
        return [x.get("name", "") for x in value if x.get("name")]
    if kind == "select":
        return [value.get("name", "")] if value and value.get("name") else []
    if kind in ("title", "rich_text"):
        return [rich_text(value)] if rich_text(value) else []
    text = prop_text(prop)
    return [x.strip() for x in text.split(",") if x.strip()]

def clean_markup(value):
    value = re.sub(r"<[^>]*>", "", value or "")
    return re.sub(r"\\([*_])", r"\1", value).strip()

def slug(value):
    value = re.sub(r"[^\w가-힣-]+", "-", value.lower()).strip("-")
    return value or "item"

def main():
    rows = []
    cursor = None
    while True:
        payload = {"page_size": 100}
        if cursor:
            payload["start_cursor"] = cursor
        result = api(f"data_sources/{DATA_SOURCE_ID}/query", payload)
        rows.extend(result.get("results", []))
        if not result.get("has_more"):
            break
        cursor = result.get("next_cursor")

    grouped = OrderedDict()
    for page in rows:
        props = page.get("properties", {})
        project = prop_text(props.get("작품명")).strip() or "기타"
        raw_title = prop_text(props.get("이름")).strip()
        title = clean_markup(raw_title)
        if not title:
            title = "제목 미등록"
        # The Notion title commonly ends with ｜캐릭터명. Keep the preceding copy as the intro.
        parts = re.split(r"[｜|]", title)
        if len(parts) > 1 and parts[-1].strip():
            character_name = parts[-1].strip()
            description = "｜".join(parts[:-1]).strip()
        else:
            character_name = title
            description = title

        genres = prop_list(props.get("장르"))
        platforms = prop_list(props.get("플랫폼"))
        page_url = page.get("url", "")
        cover = page.get("cover") or {}
        image = ""
        if cover.get("type") == "external":
            image = cover.get("external", {}).get("url", "")
        elif cover.get("type") == "file":
            image = cover.get("file", {}).get("url", "")

        if project not in grouped:
            grouped[project] = {
                "id": slug(project),
                "title": project,
                "genre": " · ".join(dict.fromkeys(genres)),
                "emoji": "📁",
                "image": "",
                "color": "linear-gradient(135deg, #38465c, #151923)",
                "characters": [],
            }
        work = grouped[project]
        if not work["genre"] and genres:
            work["genre"] = " · ".join(genres)
        work["characters"].append({
            "id": slug(character_name) + "-" + page.get("id", "")[:8],
            "name": character_name,
            "role": " · ".join(genres[:2]),
            "emoji": "✦",
            "image": image,
            "color": "linear-gradient(135deg, #38465c, #151923)",
            "bio": description,
            "traits": ["장르: " + ", ".join(genres)] if genres else [],
            "url": page_url,
            "platforms": platforms,
        })

    works = list(grouped.values())
    for work in works:
        work["characters"].sort(key=lambda c: c["name"])
    output = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "source": "Notion ARCHIVE", "works": works}
    os.makedirs("data", exist_ok=True)
    with open("data/archive.json", "w", encoding="utf-8") as file:
        json.dump(output, file, ensure_ascii=False, indent=2)
    print(f"Generated {len(works)} projects / {sum(len(w['characters']) for w in works)} characters")

if __name__ == "__main__":
    main()

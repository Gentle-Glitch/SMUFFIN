#!/usr/bin/env python3
"""Sync the public Projects archive from the Notion ARCHIVE data source."""
import json, os, re, time, urllib.error, urllib.request
from collections import OrderedDict

DATA_SOURCE_ID = "432967ea-44e1-8006-88db-000b06bdf103"
NOTION_VERSION = "2025-09-03"
TOKEN = os.environ.get("NOTION_TOKEN")
if not TOKEN:
    raise SystemExit("NOTION_TOKEN secret is missing")

def api(path, payload=None):
    request = urllib.request.Request(
        "https://api.notion.com/v1/" + path.lstrip("/"),
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization":"Bearer "+TOKEN,"Notion-Version":NOTION_VERSION,"Content-Type":"application/json"},
        method="POST" if payload is not None else "GET")
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            body=exc.read().decode("utf-8","replace")
            if exc.code == 429 or exc.code >= 500:
                time.sleep(2 ** attempt); continue
            raise RuntimeError(f"Notion API {exc.code}: {body}") from exc
    raise RuntimeError("Notion API retry limit exceeded")

def rich(items):
    return "".join(x.get("plain_text", "") for x in (items or []))

def prop_text(prop):
    if not prop: return ""
    kind=prop.get("type"); value=prop.get(kind)
    if kind in ("title","rich_text"): return rich(value)
    if kind == "select": return (value or {}).get("name","")
    if kind == "multi_select": return ", ".join(x.get("name","") for x in value or [])
    if kind == "url": return value or ""
    return str(value) if value is not None else ""

def prop_list(prop):
    if not prop: return []
    kind=prop.get("type"); value=prop.get(kind)
    if kind == "multi_select": return [x.get("name","") for x in value or []]
    if kind == "select": return [value.get("name","")] if value else []
    return []

def slug(value):
    value=re.sub(r"[^\w가-힣-]+","-",value.lower()).strip("-")
    return value or "item"

def page_blocks(page_id):
    """Read page body, collect first image and outbound URLs."""
    cursor=None; image_url=""; links=[]
    while True:
        path=f"blocks/{page_id}/children?page_size=100"
        if cursor: path += "&start_cursor="+cursor
        result=api(path)
        for block in result.get("results",[]):
            kind=block.get("type",""); obj=block.get(kind,{})
            if kind == "image" and not image_url:
                file=obj.get("file") or obj.get("external") or {}
                image_url=file.get("url","")
            for item in obj.get("rich_text",[]):
                link=(item.get("href") or (item.get("text") or {}).get("link") or {}).get("url") if isinstance(item.get("href") or (item.get("text") or {}).get("link"),dict) else item.get("href")
                if link and link.startswith("http") and "notion." not in link:
                    links.append(link)
            if block.get("has_children"):
                child_image, child_links=page_blocks(block["id"])
                if not image_url: image_url=child_image
                links.extend(child_links)
        if not result.get("has_more"): break
        cursor=result.get("next_cursor")
    return image_url, list(dict.fromkeys(links))

def download_image(url, page_id):
    if not url: return ""
    try:
        request=urllib.request.Request(url,headers={"User-Agent":"SMUFFIN-Archive-Sync"})
        with urllib.request.urlopen(request,timeout=30) as response:
            content_type=response.headers.get("Content-Type","").split(";")[0].lower()
            ext={"image/jpeg":".jpg","image/png":".png","image/webp":".webp","image/gif":".gif"}.get(content_type)
            if not ext: return ""
            os.makedirs("images/notion",exist_ok=True)
            path=f"images/notion/{page_id.replace('-','')}{ext}"
            with open(path,"wb") as out: out.write(response.read())
            return "../images/notion/"+os.path.basename(path)
    except Exception as exc:
        print(f"Image skipped for {page_id}: {exc}")
        return ""

def main():
    rows=[]; cursor=None
    while True:
        payload={"page_size":100}
        if cursor: payload["start_cursor"]=cursor
        result=api(f"data_sources/{DATA_SOURCE_ID}/query",payload)
        rows.extend(result.get("results",[]))
        if not result.get("has_more"): break
        cursor=result.get("next_cursor")

    grouped=OrderedDict()
    for page in rows:
        props=page.get("properties",{})
        project=prop_text(props.get("작품명")).strip() or "기타"
        raw_title=prop_text(props.get("이름")).strip()
        # Notion rich-text formatting is represented by annotations; remove any literal markup defensively.
        title=re.sub(r"<[^>]+>","",raw_title).replace("\\*","*").strip()
        parts=re.split(r"[｜|]",title)
        if len(parts)>1 and parts[-1].strip():
            name=parts[-1].strip()
            bio="｜".join(parts[:-1]).strip()
        else:
            name=title or "이름 미등록"
            bio=""
        genres=prop_list(props.get("장르"))
        platforms=prop_list(props.get("플랫폼"))
        page_id=page["id"]
        body_image, body_links=page_blocks(page_id)
        image=download_image(body_image,page_id) if body_image else ""
        if project not in grouped:
            grouped[project]={"id":slug(project),"title":project,"genre":" · ".join(genres),
                "emoji":"📁","image":"","color":"linear-gradient(135deg,#38465c,#151923)","characters":[]}
        work=grouped[project]
        if not work["genre"] and genres: work["genre"]=" · ".join(genres)
        work["characters"].append({"id":slug(name)+"-"+page_id[:8],"name":name,
            "role":" · ".join(genres[:2]),"emoji":"✦","image":image,
            "color":"linear-gradient(135deg,#38465c,#151923)","bio":bio,
            "traits":["장르: "+", ".join(genres)] if genres else [],
            "url":page.get("url",""),"platforms":platforms,"links":body_links})
    works=list(grouped.values())
    for work in works: work["characters"].sort(key=lambda c:c["name"])
    total=sum(len(w["characters"]) for w in works)
    if total == 0: raise RuntimeError("Notion returned zero archive records; refusing to overwrite the public archive.")
    output={"generated_at":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),
            "source":"Notion ARCHIVE","works":works}
    os.makedirs("data",exist_ok=True)
    with open("data/archive.json","w",encoding="utf-8") as f:
        json.dump(output,f,ensure_ascii=False,indent=2)
    print(f"Generated {len(works)} projects / {total} characters")

if __name__ == "__main__": main()

"""把 OCR 成品 Markdown 渲染成 HTML，同時抽出章節目錄（TOC）。

要點：
- 清掉 OCR 留下的頁碼註釋（<!-- file page NNNN -->，可能帶轉義反斜槓）。
- 啓用表格（學術書大量用表格）。
- 給每個標題加唯一 id，供左側目錄錨點跳轉。
- 不放行原始 HTML（html=False），避免注入。
"""
import re
import unicodedata
from markdown_it import MarkdownIt

_COMMENT_RE = re.compile(r"<\\?!--.*?-->", re.DOTALL)        # 含被 OCR 轉義的 <\!-- -->
_CODE_FENCE_WRAP_RE = re.compile(r"^```markdown\s*\n(.*?)\n```[ \t]*$", re.DOTALL | re.MULTILINE)


def _preprocess(text: str) -> str:
    text = _COMMENT_RE.sub("", text)
    # 個別頁被整段 ```markdown ... ``` 包裹（Wackernagel 殘留），拆掉外層 fence
    text = _CODE_FENCE_WRAP_RE.sub(lambda m: m.group(1), text)
    return text


def _slugify(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).strip().lower()
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"[^\w\-]", "", s)          # \w 含 Unicode 字母/數字（天城體/IAST 可保留）
    return s.strip("-")[:80] or "sec"


def _make_md() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False})
    md.enable("table")
    return md


def render(text: str, toc_max_level: int = 3, *, scholarly_markup: bool = False):
    """返回 (html, toc)。toc 是 [{level, id, text}, ...]。"""
    md = _make_md()
    tokens = md.parse(_preprocess(text))
    toc = []
    seen = {}
    for i, tok in enumerate(tokens):
        if tok.type != "heading_open":
            continue
        level = int(tok.tag[1])
        title = tokens[i + 1].content if i + 1 < len(tokens) else ""
        base = _slugify(title)
        n = seen.get(base, 0)
        seen[base] = n + 1
        slug = base if n == 0 else f"{base}-{n}"
        tok.attrSet("id", slug)
        if level <= toc_max_level and title.strip():
            toc.append({"level": level, "id": slug, "text": title})
    html = md.renderer.render(tokens, md.options, {})
    if scholarly_markup:
        # Opt-in for the approved Gotō transcription only. All other HTML
        # remains escaped; never enable MarkdownIt's global html option.
        for tag in ("sup", "sub", "em", "strong", "br", "br/"):
            for slash in ("", "/"):
                escaped = "&lt;" + slash + tag + "&gt;"
                html = html.replace(escaped, "<" + slash + tag + ">")
        html = html.replace('&lt;span style=&quot;border:1px solid currentColor&quot;&gt;',
                            '<span style="border:1px solid currentColor">')
        html = html.replace('&lt;/span&gt;', '</span>')
        html = re.sub(r'&lt;a id=&quot;(page-\d{3})&quot;&gt;&lt;/a&gt;',
                      r'<a id="\1"></a>', html)
    return html, toc

"""Print a local carousel template. Python 3.9+, no packages."""
import argparse
import base64
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import warnings

POLICY = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'"
RESOURCE = re.compile(r'''(?P<lead>\burl\(\s*|\bsrc\s*=\s*)(['"])([^'"]+)\2''', re.I)


def browser():
    for name in ("chrome", "msedge", "chromium", "chromium-browser", "google-chrome"):
        if shutil.which(name):
            return shutil.which(name)
    for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if os.getenv(key):
            for app in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe",
                        "Chromium/Application/chrome.exe"):
                path = Path(os.environ[key]) / app
                if path.is_file():
                    return str(path)
    for root in (Path("/Applications"), Path.home() / "Applications"):
        for app in ("Google Chrome", "Microsoft Edge", "Chromium"):
            path = root / (app + ".app") / "Contents/MacOS" / app
            if path.is_file():
                return str(path)


def standalone(source):
    if str(source).startswith(("//", "\\\\")) or source.suffix.lower() != ".html":
        raise ValueError("Local HTML required")
    raw = source.read_text(encoding="utf-8-sig")
    if not re.match(r'\s*(?:<!doctype html>\s*)?<html(?: lang="he" dir="rtl")?>\s*<head>', raw, re.I):
        raise ValueError("Use the supplied static document header")
    if re.search(r"<\s*(script|iframe|frame|base|object|embed|link|form|audio|video|animate\w*|set)\b|"
                 r"@import|http-equiv|\bon\w+\s*=|\bhref\s*=\s*['\"]?(?!['\"#])|"
                 r"\b(?:srcset|poster)\s*=|(?:url\(|\bsrc=)(?!['\"#])", raw, re.I):
        raise ValueError("Use only static template markup and quoted local files")
    root = source.resolve().parent

    def embed(m):
        name = m[3]
        if name.startswith("#"):
            return m[0]
        if ":" in name or "\\" in name or name.startswith("/") or ".." in Path(name).parts:
            raise ValueError("Unsafe asset path")
        path = (root / name).resolve()
        mime = {".woff2": "font/woff2", ".png": "image/png", ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(path.suffix.lower())
        if not mime or root not in path.parents or not path.is_file():
            raise ValueError("Missing or invalid asset: " + name)
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f'{m[1]}"data:{mime};base64,{data}"'

    html = RESOURCE.sub(embed, raw)
    if html.count("<head>") != 1 or "</body>" not in html:
        raise ValueError("Use the supplied template")
    return html.replace("<head>", f'<head><meta http-equiv="Content-Security-Policy" content="{POLICY}">')


CHECK = """
Promise.all([document.fonts.ready,...Array.from(document.images,i=>i.decode())]).then(()=>{
 const pages=[...document.querySelectorAll('body > section')], bad=[], gaps=[];
 for(const f of document.fonts) if(f.status==='error') bad.push('font');
 pages.forEach((s,i)=>{
   const r=s.getBoundingClientRect();
   const boxes=[...s.querySelectorAll(':scope > header,:scope > main > *,:scope > footer')]
     .map(e=>e.getBoundingClientRect()).filter(b=>b.width && b.height).sort((a,b)=>a.top-b.top);
   let edge=r.top, gap=0;
   for(const b of boxes){
     gap=Math.max(gap,b.top-edge);
     edge=Math.max(edge,b.bottom);
   }
   gap=Math.round(Math.max(gap,r.bottom-edge));
   if(boxes.length && gap>220) gaps.push((i+1)+'='+gap+'px');
   if(r.width!==1080 || r.height!==1350) bad.push(i+1);
   for(const e of [s,...s.querySelectorAll('*')]){
     if(e instanceof SVGElement && e.tagName!=='svg') continue;
     const b=e.getBoundingClientRect();
     if(b.width && (b.left<r.left-1 || b.right>r.right+1 || b.top<r.top-1 ||
        b.bottom>r.bottom+1 || ((s===e || getComputedStyle(e).overflow!=="visible") && (e.scrollWidth>e.clientWidth+1 || e.scrollHeight>e.clientHeight+1))))
        bad.push((i+1)+'/'+e.tagName+'.'+e.className);
   }
 });
 document.body.setAttribute('data-gaps',gaps.join(','));
 document.body.setAttribute('data-result',pages.length+':'+bad.join(','));
});
"""


def verify(pdf, count):
    if not count or len(re.findall(rb"/Type\s*/Page\b", pdf)) != count:
        raise ValueError("PDF page count mismatch")
    sizes = re.findall(rb"/MediaBox\s*\[0 0 ([\d.]+) ([\d.]+)\]", pdf)
    if len(sizes) != count or any(abs(float(w)-810)>1 or abs(float(h)-1012.5)>1 for w,h in sizes):
        raise ValueError("Unexpected Chromium page size")


def render(source, out, single=False):
    html = standalone(source)
    exe = browser()
    if not exe:
        raise ValueError("אין דפדפן מתאים. אפשר לשמור ידנית לפי מדריך הקרוסלה")
    if str(out).startswith(("//", "\\\\")) or out.exists():
        raise ValueError("Choose a new output folder")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        page = root / "deck.html"
        result = root / "output"
        result.mkdir()

        def run(doc, *args):
            page.write_text(doc, encoding="utf8")
            return subprocess.run([exe, "--headless", "--no-first-run", "--no-default-browser-check",
                "--disable-background-networking", "--disable-extensions", "--disable-sync",
                "--host-resolver-rules=MAP * ~NOTFOUND", "--force-device-scale-factor=1",
                "--window-size=1080,1350", "--hide-scrollbars", "--virtual-time-budget=2000",
                f"--user-data-dir={root / 'profile'}", *args, page.as_uri()],
                capture_output=True, timeout=45, check=True, shell=False).stdout

        nonce = secrets.token_hex(16)
        probe = html.replace(POLICY, POLICY + f"; script-src 'nonce-{nonce}'", 1)
        probe = probe.replace("</body>", f'<script nonce="{nonce}">{CHECK}</script></body>')
        dom = run(probe, "--dump-dom")
        match = re.search(rb'<body[^>]* data-result="(\d+):([^"]*)"', dom)
        if not match or not int(match[1]) or match[2]:
            raise ValueError("Overflow or asset error: " + (match[2].decode() if match else "no result"))
        count = int(match[1])
        gaps = re.search(rb'<body[^>]* data-gaps="([0-9px,=]+)"', dom)
        if gaps:
            warnings.warn("Vertical gap over 220px (slide=gap): " + gaps[1].decode())
        pdf = result / "carousel.pdf"
        run(html, "--no-pdf-header-footer", f"--print-to-pdf={pdf}")
        data = pdf.read_bytes()
        verify(data, count)
        # Chromium rounds up to device pixels. Trim the blank edge without moving xref offsets.
        data = re.sub(rb"/MediaBox \[0 0 810 1013\.0\d+\]",
                      lambda m: b"/MediaBox [0 0 810 1012.5]".ljust(len(m[0])), data)
        verify(data, count)
        pdf.write_bytes(data)
        for i in range(1, count+1):
            css = f"<style>body>section:not(:nth-of-type({i})){{display:none}}</style>"
            png = result / f"{i:02}.png"
            run(html.replace("</head>", css+"</head>"), f"--screenshot={png}")
            if png.read_bytes()[16:24] != bytes.fromhex("0000043800000546"):
                raise ValueError("Unexpected PNG dimensions")
        if single:
            (result / "carousel.html").write_text(html, encoding="utf8")
        shutil.copytree(result, out)
        print(count, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--single", action="store_true")
    args = parser.parse_args()
    try:
        render(args.source, args.out, args.single)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, str(exc) + "\n")



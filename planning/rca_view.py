"""Render an RCA markdown report (with Mermaid) as an HTML page and open it in Chrome."""
import json
import pathlib
import subprocess
import sys

md_path = pathlib.Path(sys.argv[1])
out = pathlib.Path("/tmp/rca") / (md_path.stem + ".html")
out.parent.mkdir(exist_ok=True)
md = json.dumps(md_path.read_text()).replace("</", "<\\/")

out.write_text(f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{md_path.stem}</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/github-markdown-css@5/github-markdown-light.min.css">
<style>
  body {{ background:#1B2430; margin:0; padding:32px; }}
  .markdown-body {{ max-width:1000px; margin:0 auto; padding:40px 48px; border-radius:12px; }}
  .banner {{ max-width:1000px; margin:0 auto 16px; color:#F0A23B; font:600 13px Arial; letter-spacing:2px; }}
  .mermaid {{ background:#fff; text-align:center; }}
</style></head>
<body>
<div class="banner">ON-CALL COPILOT · AI SRE AGENT · ROOT-CAUSE REPORT</div>
<article class="markdown-body" id="c"></article>
<script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
<script type="module">
  import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";
  document.getElementById("c").innerHTML = marked.parse({md});
  document.querySelectorAll("code.language-mermaid").forEach(code => {{
    const div = document.createElement("div");
    div.className = "mermaid";
    div.textContent = code.textContent;
    code.parentElement.replaceWith(div);
  }});
  mermaid.initialize({{ startOnLoad: false, theme: "default" }});
  await mermaid.run();
</script>
</body></html>""")
subprocess.run(["open", "-a", "Google Chrome", str(out)], check=True)
print(out)

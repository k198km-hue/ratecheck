import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_build(tmp_path, env_extra=None):
    out = tmp_path / "dist"
    env = dict(os.environ)
    env.pop("CONTEXT_DEV_API_KEY", None)
    env.pop("POLAR_CHECKOUT_URL", None)
    env.pop("POLAR_ORGANIZATION_ID", None)
    env.pop("POLAR_BENEFIT_ID", None)
    env.pop("RATECHECK_PREVIEW_CODE", None)
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run([sys.executable, str(ROOT / "build.py"), "--out", str(out)],
                          capture_output=True, text=True, env=env, cwd=str(ROOT))
    return proc, out


def test_build_outputs(tmp_path):
    proc, out = run_build(tmp_path)
    assert proc.returncode == 0, proc.stderr
    for rel in ["index.html", "report.html", "terms.html", "privacy.html", "404.html", "config.js",
                "data/benchmarks.json", "robots.txt", "sitemap.xml", "assets/og-image.png",
                "assets/favicon.svg", "css/styles.css", "css/report.css", "js/app.js", "js/report.js",
                "assets/fonts/fonts.css"]:
        assert (out / rel).exists(), rel
    html = (out / "index.html").read_text("utf-8")
    assert "__DATE__" not in html and "__SITE_URL__" not in html and "__CONTACT_EMAIL__" not in html
    assert "k198km-hue.github.io/ratecheck" in html
    # no API key material
    for f in out.rglob("*"):
        if f.is_file() and f.suffix in (".html", ".js", ".json", ".css", ".txt", ".xml"):
            assert "ctxt_" not in f.read_text("utf-8", errors="ignore"), str(f)
    cfg = json.loads((out / "config.js").read_text("utf-8").split("=", 1)[1].rstrip(";\n"))
    assert cfg["polar"]["checkoutUrl"] == ""
    assert cfg["previewCode"] == "RATECHECK-PREVIEW"


def test_build_with_polar_checkout_hides_preview(tmp_path):
    proc, out = run_build(tmp_path, {
        "POLAR_CHECKOUT_URL": "https://buy.polar.sh/polar_cl_test123",
        "POLAR_ORGANIZATION_ID": "00000000-0000-4000-8000-000000000000",
    })
    assert proc.returncode == 0, proc.stderr
    cfg = json.loads((out / "config.js").read_text("utf-8").split("=", 1)[1].rstrip(";\n"))
    assert cfg["polar"]["checkoutUrl"] == "https://buy.polar.sh/polar_cl_test123"
    assert cfg["polar"]["organizationId"] == "00000000-0000-4000-8000-000000000000"
    assert cfg["previewCode"] == ""
    # checkout URL is public by design and appears in config.js
    assert "polar_cl_test123" in (out / "config.js").read_text("utf-8")


def test_build_fails_without_snapshot(tmp_path):
    proc = subprocess.run([sys.executable, str(ROOT / "build.py"), "--out", str(tmp_path / "d"),
                           "--snapshot", str(tmp_path / "missing.json")],
                          capture_output=True, text=True, cwd=str(ROOT))
    assert proc.returncode == 1
    assert "snapshot not found" in proc.stderr

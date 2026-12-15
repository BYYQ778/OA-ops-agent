"""Run an offline browser smoke test against a disposable loopback-only OA server.

Run with a Python containing Playwright. Pass the project's Python and an output directory.
"""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SERVER = """
import socket, sys, threading, uvicorn
from ui.server import create_app
sock = socket.socket()
sock.bind(('127.0.0.1', 0))
print('PORT='+str(sock.getsockname()[1]), flush=True)
server = uvicorn.Server(uvicorn.Config(create_app(False),log_level='warning',timeout_graceful_shutdown=2))
def stop():
    sys.stdin.readline()
    server.should_exit = True
threading.Thread(target=stop,daemon=True).start()
server.run(sockets=[sock])
"""


def check(url, out):
    errors = []
    writes = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge" if sys.platform == "win32" else None, headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: writes.append(req.url) if req.method != "GET" else None)
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_selector("#dash-connection-dot.dot-online")
        page.wait_for_timeout(650)
        assert not writes, writes
        assert not page.evaluate("typeof vis !== 'undefined' || typeof OPS_COMMANDS !== 'undefined'")
        page.screenshot(path=out / "dashboard.png")
        page.locator("#theme-toggle").click()
        page.wait_for_timeout(350)
        page.screenshot(path=out / "theme.png")
        assert page.evaluate("""() => {
          const text = getComputedStyle(document.querySelector('.page-title')).color;
          const bg = getComputedStyle(document.body).backgroundColor;
          return Math.abs(Number(text.match(/[0-9]+/)[0]) - Number(bg.match(/[0-9]+/)[0])) > 125;
        }""")
        overflow = []
        for width in (1440, 390):
            page.set_viewport_size({"width": width, "height": 860})
            for key in ("dashboard", "inspect", "log", "qa", "kb", "diag", "settings", "commands"):
                page.locator(f'[data-page="{key}"]').click()
                page.wait_for_selector(f"#page-{key}.active")
                if key == "commands":
                    page.wait_for_function("typeof OPS_COMMANDS !== 'undefined'")
                    page.fill("#cmd-search-input", "grep")
                if key == "log" and width == 1440:
                    page.fill("#log-input", "502 Bad Gateway")
                    page.get_by_role("button", name="分析内容").click()
                    page.wait_for_function("document.querySelector('#log-output').textContent.includes('502 Bad Gateway')")
                if key == "dashboard" and width == 390:
                    page.screenshot(path=out / "mobile.png")
                if key == "qa" and width == 1440:
                    page.screenshot(path=out / "chat.png")
                delta = page.evaluate("document.documentElement.scrollWidth - innerWidth")
                if delta > 1:
                    overflow.append((key, width, delta))
        print("page errors", errors, "overflow", overflow, "writes", writes, flush=True)
        browser.close()
        assert not errors and not overflow
        assert writes == [url + "/api/log/analyze"]


if __name__ == "__main__":
    target = Path(sys.argv[2]).resolve()
    target.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=target) as temp:
        env = dict(os.environ, PYTHONPATH="", OA_ENABLE_BACKGROUND_STARTUP="0", OA_DATA_DIR=temp,
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", OA_LLM_API_KEY="", OA_AUTH_BYPASS_LOOPBACK="1")
        with (target / "server.log").open("w", encoding="utf-8") as log:
            proc = subprocess.Popen([sys.argv[1], "-c", SERVER], cwd=ROOT, env=env,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True)
            try:
                line = next((line for line in proc.stdout if line.startswith("PORT=")), "")
                assert line, "see server.log"
                url = "http://127.0.0.1:" + line.strip().split("=")[1]
                http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                for _ in range(100):
                    try:
                        with http.open(url + "/api/health", timeout=1):
                            break
                    except OSError:
                        time.sleep(.1)
                check(url, target)
            finally:
                if proc.poll() is None:
                    proc.stdin.close()
                proc.wait(timeout=10)

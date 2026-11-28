from werkzeug.serving import WSGIRequestHandler
WSGIRequestHandler.protocol_version = "HTTP/1.1"
from flask import Flask, request, make_response
from playwright.sync_api import sync_playwright
import threading
import hashlib
import base64
import queue
import time

app = Flask(__name__)
cmd_queue = queue.Queue()
last_action_time = 0.0
last_frame_hash = ""
last_good_jpeg = b""
current_vp = {"width": 360, "height": 440}
history_stack = []
page_loading = False
load_start_time = 0.0
cdp = None

def run_on_browser(fn):
    res_q = queue.Queue()
    cmd_queue.put((fn, res_q))
    status, val = res_q.get()
    if status == "err":
        raise val
    return val

def get_req_size():
    w = int(request.args.get("w", current_vp["width"]))
    h = int(request.args.get("h", current_vp["height"]))
    return w, h

def apply_viewport(page, w, h):
    global last_frame_hash
    if w != current_vp["width"] or h != current_vp["height"]:
        current_vp["width"] = w
        current_vp["height"] = h
        last_frame_hash = ""
        page.set_viewport_size({"width": w, "height": h})

def fast_grab_jpeg(quality=18):
    global last_good_jpeg
    try:
        res = cdp.send("Page.captureScreenshot", {
            "format": "jpeg",
            "quality": quality,
            "fromSurface": True,
            "optimizeForSpeed": True
        })
        last_good_jpeg = base64.b64decode(res["data"])
    except Exception:
        pass
    return last_good_jpeg

def record_url(page):
    try:
        u = page.url
        if u and u.startswith("http") and (not history_stack or history_stack[-1] != u):
            history_stack.append(u)
            if len(history_stack) > 100:
                history_stack.pop(0)
    except Exception:
        pass

def make_jpeg_resp(jpeg_bytes):
    resp = make_response(jpeg_bytes)
    resp.headers["Content-Type"] = "image/jpeg"
    resp.headers["Content-Length"] = str(len(jpeg_bytes))
    active_load = (time.time() - load_start_time < 0.9) or (page_loading and time.time() - load_start_time < 3.5)
    resp.headers["X-Loading"] = "1" if active_load else "0"
    return resp

@app.route("/")
@app.route("/screen")
def screen():
    global last_frame_hash
    if time.time() - last_action_time < 0.02 or not cmd_queue.empty():
        return ("", 204)
    w, h = get_req_size()
    try:
        def task(page):
            global last_frame_hash
            apply_viewport(page, w, h)
            record_url(page)
            jpg = fast_grab_jpeg(quality=18)
            if not jpg:
                return None
            hsh = hashlib.md5(jpg).hexdigest()
            if hsh == last_frame_hash:
                return None
            last_frame_hash = hsh
            return jpg
        jpg = run_on_browser(task)
        if jpg is None:
            return ("", 204)
        return make_jpeg_resp(jpg)
    except Exception:
        return ("", 204)

@app.route("/goto")
def goto():
    global last_action_time, page_loading, load_start_time, last_frame_hash
    last_action_time = time.time()
    load_start_time = time.time()
    page_loading = True
    last_frame_hash = ""
    w, h = get_req_size()
    url = request.args.get("url", "").strip()
    if "." not in url and not url.startswith("http") and url:
        url = "https://duckduckgo.com" + url.replace(" ", "+")
    elif url and not url.startswith("http"):
        url = "https://" + url

    def task(page):
        global page_loading
        apply_viewport(page, w, h)
        if url.lower() == "bookmarks":
            page.set_content("""<body style='font-family:sans-serif;background:#111;color:#fff;margin:0;padding:12px;'><h3 style='margin:0 0 10px 0;text-align:center;'>Storm 2 Bookmarks</h3><div style='display:grid;grid-template-columns:1fr 1fr;gap:10px;'><a href='https://youtube.com' style='background:#c00;color:#fff;padding:16px;text-align:center;text-decoration:none;border-radius:8px;font-weight:bold;'>YouTube</a><a href='https://bbc.co.uk' style='background:#900;color:#fff;padding:16px;text-align:center;text-decoration:none;border-radius:8px;font-weight:bold;'>BBC News</a><a href='https://wikipedia.org' style='background:#333;color:#fff;padding:16px;text-align:center;text-decoration:none;border-radius:8px;font-weight:bold;'>Wikipedia</a><a href='https://duckduckgo.com' style='background:#d64;color:#fff;padding:16px;text-align:center;text-decoration:none;border-radius:8px;font-weight:bold;'>DuckDuckGo</a><a href='https://google.com' style='background:#26c;color:#fff;padding:16px;text-align:center;text-decoration:none;border-radius:8px;font-weight:bold;'>Google</a><a href='https://reddit.com' style='background:#e52;color:#fff;padding:16px;text-align:center;text-decoration:none;border-radius:8px;font-weight:bold;'>Reddit</a></div></body>""")
        elif url:
            try:
                page.goto(url, wait_until="commit", timeout=8000)
                record_url(page)
            except Exception as e:
                print("Load error:", e)
                page_loading = False
        return fast_grab_jpeg(quality=24)

    return make_jpeg_resp(run_on_browser(task))

@app.route("/back")
def back():
    global last_action_time, page_loading, load_start_time, last_frame_hash
    last_action_time = time.time()
    load_start_time = time.time()
    page_loading = True
    last_frame_hash = ""
    w, h = get_req_size()

    def task(page):
        global page_loading
        apply_viewport(page, w, h)
        if len(history_stack) > 1:
            history_stack.pop()
            prev_url = history_stack[-1]
            try:
                page.goto(prev_url, wait_until="commit", timeout=8000)
            except Exception:
                page_loading = False
        else:
            try:
                page.go_back(wait_until="commit", timeout=4000)
            except Exception:
                page_loading = False
        return fast_grab_jpeg(quality=24)

    return make_jpeg_resp(run_on_browser(task))

@app.route("/click")
def click():
    global last_action_time, last_frame_hash
    last_action_time = time.time()
    last_frame_hash = ""
    w, h = get_req_size()
    x = int(request.args.get("x", 0))
    y = int(request.args.get("y", 0))

    def task(page):
        apply_viewport(page, w, h)
        page.mouse.click(x, y)
        record_url(page)
        return fast_grab_jpeg(quality=22)

    return make_jpeg_resp(run_on_browser(task))

@app.route("/scroll")
def scroll():
    global last_action_time, last_frame_hash
    last_action_time = time.time()
    last_frame_hash = ""
    w, h = get_req_size()
    dy = int(int(request.args.get("dy", 200)) * 1.4)

    def task(page):
        apply_viewport(page, w, h)
        page.evaluate(f"window.scrollBy({{top: {dy}, left: 0, behavior: 'instant'}})")
        return fast_grab_jpeg(quality=18)

    return make_jpeg_resp(run_on_browser(task))

@app.route("/type")
def type_text():
    global last_action_time, page_loading, load_start_time, last_frame_hash
    last_action_time = time.time()
    load_start_time = time.time()
    page_loading = True
    last_frame_hash = ""
    w, h = get_req_size()
    text = request.args.get("text", "")

    def task(page):
        apply_viewport(page, w, h)
        has_focus = page.evaluate("""() => {
            const el = document.activeElement;
            if (!el) return false;
            const tag = el.tagName.toLowerCase();
            return tag === 'input' || tag === 'textarea' || el.isContentEditable;
        }""")
        if not has_focus:
            try:
                search_toggle = page.locator("button[aria-label*='Search' i]:visible, [role='button'][aria-label*='Search' i]:visible").first
                if search_toggle.count() > 0:
                    search_toggle.click(timeout=1000)
            except Exception:
                pass
            try:
                search_box = page.locator("input[type='search']:visible, input[name='search_query']:visible, input[type='text']:visible, input:not([type='hidden']):not([type='checkbox']):not([type='radio']):not([type='submit']):not([type='button']):visible, textarea:visible").first
                if search_box.count() > 0:
                    search_box.click(timeout=1500)
            except Exception as e:
                print("Search focus error:", e)
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        page.keyboard.type(text)
        page.keyboard.press("Enter")
        record_url(page)
        return fast_grab_jpeg(quality=24)

    return make_jpeg_resp(run_on_browser(task))

def on_nav_start(frame):
    global page_loading, load_start_time
    if frame == page.main_frame:
        page_loading = True
        load_start_time = time.time()

def on_nav_end(frame):
    global page_loading
    if frame == page.main_frame:
        page_loading = False


@app.route("/reload")
def reload_page():
    global last_action_time, page_loading, load_start_time, last_frame_hash
    last_action_time = time.time()
    load_start_time = time.time()
    page_loading = True
    last_frame_hash = ""
    w, h = get_req_size()
    def task(page):
        apply_viewport(page, w, h)
        try:
            page.reload(wait_until="commit", timeout=8000)
        except Exception:
            pass
        return fast_grab_jpeg(quality=24)
    return make_jpeg_resp(run_on_browser(task))

if __name__ == "__main__":
    threading.Thread(
        target=lambda: app.run(host="0.0.0.0", port=10000, threaded=True, use_reloader=False),
        daemon=True
    ).start()

    print("Starting stealth persistent GPU turbo browser...")
    pw = sync_playwright().start()
    context = pw.chromium.launch_persistent_context(
        "/tmp/chrome_profile",
        headless=True,
        args=[
            "--no-sandbox",
            "--disable-dev-shm-usage",
            
            "--disable-blink-features=AutomationControlled"
        ],
        viewport={"width": 360, "height": 440},
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    context.add_init_script("""
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
// Force eager loading of all lazy images immediately
const OrigIO = window.IntersectionObserver;
window.IntersectionObserver = function(cb, opts) {
    return new OrigIO(cb, Object.assign({}, opts, { rootMargin: '3000px 0px 3000px 0px' }));
};
const fitAndPreload = () => {
    document.querySelectorAll('img[loading="lazy"]').forEach(img => img.loading = 'eager');
    const sw = document.documentElement.scrollWidth;
    if (sw > window.innerWidth + 5) {
        document.body.style.zoom = (window.innerWidth / sw).toFixed(3);
    }
};
window.addEventListener('DOMContentLoaded', () => { window.scrollTo(0, 0); fitAndPreload(); });
window.addEventListener('load', () => { window.scrollTo(0, 0); fitAndPreload(); });
setInterval(fitAndPreload, 1000);
""")
    context.add_cookies([
        {"name": "CONSENT", "value": "PENDING+987", "domain": ".youtube.com", "path": "/"},
        {"name": "SOCS", "value": "CAESEwgDEgk2ODE4MTI4MjQaAmVuIAEaBgiA_LyaBg", "domain": ".youtube.com", "path": "/"},
        {"name": "SOCS", "value": "CAESEwgDEgk2ODE4MTI4MjQaAmVuIAEaBgiA_LyaBg", "domain": ".google.com", "path": "/"},
    ])
    def block_bloat(route):
        url = route.request.url
        if route.request.resource_type == "font" or any(
            bad in url for bad in ("doubleclick.net", "googlesyndication", "google-analytics", "adsystem", "adservice")
        ):
            route.abort()
        else:
            route.continue_()
    context.route("**/*", block_bloat)

    page = context.new_page()
    cdp = context.new_cdp_session(page)
    page.on("framenavigated", on_nav_start)
    page.on("domcontentloaded", on_nav_end)
    page.on("load", on_nav_end)
    page.set_content("<body style='font-family:sans-serif;text-align:center;padding-top:120px;'><h2>Storm 2 Turbo Ready!</h2><p>Stealth profile + 2.5x scroll + CDP capture active.</p></body>")
    print("Turbo browser ready!")

    while True:
        fn, res_q = cmd_queue.get()
        try:
            res_q.put(("ok", fn(page)))
        except Exception as e:
            res_q.put(("err", e))






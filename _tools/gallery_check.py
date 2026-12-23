"""Verify standalone galleries offline in wide and narrow Chromium contexts."""

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

if __package__:
    from _tools import gallery
else:
    import gallery


def check(page, path: Path) -> None:
    """Checks all payloads, hot links and fragment navigation offline."""
    items = gallery.read(path)[1]
    web = path.name == "web-menus.html"
    dialog = "#preview" if web else "#dialog"
    page.goto(path.resolve().as_uri())
    page.wait_for_load_state("networkidle")
    assert page.evaluate("""async () => {
      for (const [id, record] of Object.entries(data)) {
        const pic = typeof img === 'function' ? img(id) : frame(id);
        await pic.decode();
        if(!pic.naturalWidth || !pic.naturalHeight) return false;
        if(record.targets?.some(([x,y,w,h,target]) =>
            x<0 || y<0 || w<1 || h<1 || x+w>270 || y+h>240 ||
            data[target]?.app!==record.app))return false;
        if(typeof frame === "function" && !record.plate &&
           (pic.naturalWidth!==270 || pic.naturalHeight!==240)) return false;
      }
      return true;
    }""")
    for width in (1280, 375):
        page.set_viewport_size({"width": width, "height": 850})
        for app in sorted({row["app"] for row in items.values()}):
            page.locator('[data-mode="' + app + '"]').click()
            expected = sum(r["app"] == app for r in items.values())
            assert page.locator(".card").count() == expected
            assert page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            )
        if web:
            assert page.evaluate("""() => {
              const pairs = new Map();
              for (const [id,r] of Object.entries(data)) {
                const key=r.app+"/"+r.pair;
                if(!r.pair) return false;
                if(!pairs.has(key)) pairs.set(key,new Set());
                const layouts=pairs.get(key);
                if(layouts.has(r.layout))return false;
                layouts.add(r.layout);
              }
              return [...pairs.values()].every(v=>v.has("桌面")&&v.has("窄屏")&&v.size===2);
            }""")
        else:
            for mode in ("overview", "uninstall"):
                page.locator(f'[data-mode="{mode}"]').click()
                listed = page.locator(".card").evaluate_all(
                    "nodes=>[...new Set(nodes.map(n=>data[n.dataset.screen].app))]"
                )
                assert set(listed) == set(gallery.APPS.values())
            page.locator('[data-mode="ai"]').click()
            page.locator('[data-screen="ai-home"]').click()
            for target in (
                "settings",
                "settings-2",
                "uninstall",
                "purge",
                "again",
                "removed",
            ):
                page.locator(f'[data-to="ai-{target}"]').first.click()
            assert page.url.endswith("#shot-ai-removed")
            page.keyboard.press("Escape")
        key = (
            next(k for k in items if k.startswith("clash-live") or k == "c1")
            if ("clash-live" in items or "c1" in items)
            else next(iter(items))
        )
        page.goto(path.resolve().as_uri() + "#shot-" + key)
        page.wait_for_selector(dialog + "[open]")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowLeft")
        if web and key == "clash-live":
            page.click("#compare")
            assert page.locator("#zoom img").count() == 2
            page.click("#scale")
        page.keyboard.press("Escape")
        page.locator("#search").fill(items[key]["title"])
        assert page.locator(".card").count() >= 1
        page.locator("#search").fill("")
    if web:
        # Exercise the real comparison control for every desktop/phone pair.
        assert page.evaluate("""() => {
          for (const [id,row] of Object.entries(data)) {
            if (row.layout!=="桌面") continue;
            show(id);
            if ($('compare').hidden) return false;
            $('compare').click();
            const images=$('zoom').querySelectorAll('img');
            const peer=Object.keys(data).find(k=>data[k].app===row.app &&
              data[k].pair===row.pair && data[k].layout==='窄屏');
            if(images.length!==2 || images[0].src!==img(id).src ||
               images[1].src!==img(peer).src) return false;
          }
          $('preview').close();
          return true;
        }""")
    print(path.name, len(items), "offline OK")


def main() -> None:
    """Runs without any network access or device settings."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docs", type=Path, default=gallery.DOCS)
    parser.add_argument("--browser")
    args = parser.parse_args()
    with sync_playwright() as pw:
        with pw.chromium.launch(executable_path=args.browser) as browser:
            page = browser.new_page(offline=True)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "request",
                lambda r: (
                    errors.append("external request")
                    if r.url.startswith(("http:", "https:"))
                    else None
                ),
            )
            page.set_default_timeout(4000)
            folder = args.docs
            if (folder / "screenshots").is_dir():
                folder = folder / "screenshots"
            for name in ("touchscreen-menus.html", "web-menus.html"):
                check(page, folder / name)
            for app, section in (("ai-dashboard", "touch"), ("pet-go", "pet")):
                page.goto(
                    (folder / app / "touchscreen-menus.html").resolve().as_uri()
                    + "#"
                    + section
                )
                page.locator("#" + section).wait_for(state="attached")
                page.locator(
                    ".touch" if app == "ai-dashboard" else "#web"
                ).first.wait_for()
                print(app, "design preview offline OK")
            assert not errors, errors


if __name__ == "__main__":
    main()

"""Assembles the page: one file, nothing to download, no framework. Its parts are in web/."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))


def read(name):
    with open(os.path.join(HERE, "web", name), encoding="utf8") as f:
        return f.read()


def build(t=None, config=None):
    from .i18n import Translator
    t = t or Translator((config or {}).get("lang", "en"))
    body = re.sub(r"\{\{(.+?)\}\}", lambda m: t(m[1]), read("body.html"))
    words = json.dumps(t.d, ensure_ascii=False).replace("</", "<\\/")
    demo = "window.DEMO=" + json.dumps(t("Demonstration")) + ";" if (config or {}).get("demo") else ""
    return (f'<!doctype html><html lang="{t.lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>Machine map</title><link rel="icon" href="data:,">'
            f'<style>{read("style.css")}</style></head><body>{read("sprite.svg")}{body}<script>{read("d3-hierarchy.js")}</script><script>const D={words},LANG={json.dumps(t.lang)};{demo}</script><script>{read("disk.js")}</script><script>{read("drives.js")}</script><script>{read("app.js")}</script></body></html>\n')

"""One dictionary for the engine and the page. Keys are the English sentences, so a missing translation is still readable."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def table(lang):
    path = os.path.join(HERE, "lang", f"{lang}.json")
    if lang == "en" or not os.path.exists(path):
        return {}
    with open(path, encoding="utf8") as f:
        return json.load(f)


class Translator:
    def __init__(self, lang="en"):
        self.lang, self.d = lang, table(lang)

    def __call__(self, text, *args):
        text = self.d.get(text, text)
        for i, a in enumerate(args):
            text = text.replace("{%d}" % i, str(a))
        return text

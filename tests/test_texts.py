"""Every language must have the same texts, with the same {placeholders} and valid Telegram HTML."""
import re

import pytest

from bot import texts
from bot.services import threats

PLACEHOLDER = re.compile(r"{(\w+)}")
TAG = re.compile(r"</?(b|i|code|blockquote)>")


def test_every_language_has_every_text():
    for lang in texts.LANGS:
        assert set(texts.TEXTS[lang]) == set(texts.TEXTS[texts.DEFAULT_LANG]), lang
        assert lang in texts.LANG_NAMES


@pytest.mark.parametrize("key", sorted(texts.TEXTS[texts.DEFAULT_LANG]))
def test_placeholders_and_html(key):
    expected = set(PLACEHOLDER.findall(texts.TEXTS[texts.DEFAULT_LANG][key]))
    for lang in texts.LANGS:
        raw = texts.TEXTS[lang][key]
        assert set(PLACEHOLDER.findall(raw)) == expected, (lang, key)
        text = texts.t(lang, key, **{name: "x" for name in expected})
        for tag in ("b", "i", "code", "blockquote"):
            assert text.count(f"<{tag}>") == text.count(f"</{tag}>"), (lang, key, tag)
        # Anything else that looks like HTML would make Telegram refuse the message.
        assert not re.search(r"[<>&]", TAG.sub("", text)), (lang, key)


def test_telegram_length_limits():
    for lang in texts.LANGS:
        assert len(texts.t(lang, "BOT_DESCRIPTION")) <= 512
        assert len(texts.t(lang, "BOT_SHORT_DESCRIPTION")) <= 120
        for key in ("CMD_START", "CMD_LANGUAGE", "CMD_HELP"):
            assert 1 <= len(texts.t(lang, key)) <= 256


def test_language_guess():
    assert texts.guess_lang("ru") == texts.guess_lang("ru-RU") == "ru"
    assert texts.guess_lang("uz") == texts.guess_lang("en") == texts.guess_lang(None) == "uz"
    assert texts.pick_lang("ru", "uz") == "ru"
    assert texts.pick_lang(None, "ru") == "ru"
    assert texts.pick_lang("xx", None) == "uz"
    assert texts.user_lang(None, "ru") == "ru"


def test_no_talk_of_servers():
    """Users are told briefly that their messages stay in their own channel; no technical server talk."""
    for lang in texts.LANGS:
        for key, text in texts.TEXTS[lang].items():
            assert "server" not in text.lower() and "сервер" not in text.lower(), (lang, key)


@pytest.mark.parametrize("lang", texts.LANGS)
def test_every_kind_of_threat_is_explained(lang):
    for kind in threats.ORDER:
        for contact in ("<b>Ali</b>", None):
            warning = texts.threat_warning(kind, "<x>.apk", lang, contact=contact)
            assert "&lt;x&gt;.apk" in warning  # file names and sites are shown as plain text
            assert texts.t(lang, f"WHY_{kind.upper()}") in warning
            assert ("<b>Ali</b>" in warning) == bool(contact)
        in_group = texts.threat_warning(kind, "<x>.apk", lang, contact="<b>Ali</b>", group=True)
        assert (texts.t(lang, "GROUP_ADMIN_TIP") in in_group) == (kind in threats.ADMINS_SHOULD_DELETE)
    assert set(f"WHY_{kind.upper()}" for kind in threats.ORDER) == {
        key for key in texts.TEXTS[lang] if key.startswith("WHY_")}


def test_what_to_do_after_opening_is_said_for_dangerous_kinds():
    for kind in threats.ORDER:
        warning = texts.threat_warning(kind, "x", "uz")
        assert (texts.t("uz", "IF_OPENED_FILE") in warning) == (kind in texts.AFTER_FILE)
        assert (texts.t("uz", "IF_OPENED_LINK") in warning) == (kind in texts.AFTER_LINK)


def test_privacy_promise_stays_true():
    """Nothing claims that messages are kept somewhere (the archive channel is gone)."""
    for lang in texts.LANGS:
        for key, text in texts.TEXTS[lang].items():
            low = text.lower()
            assert "kanal" not in low and "канал" not in low and "o'chirilgan xabar" not in low, (lang, key)

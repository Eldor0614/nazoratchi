"""Buttons: language choice, the main panel, and the setup shortcuts."""
import logging

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from bot import texts
from bot.texts import t

log = logging.getLogger(__name__)

# "My Account" / profile editing, where Telegram keeps Chat Automation (https://core.telegram.org/api/links).
SETTINGS_URL = "tg://settings/edit"

# Callback data of inline buttons.
LANG_PREFIX = "lang:"
AGE_PREFIX = "age:"
AGE_SKIP = "skip"
PANEL_REFRESH = "panel:refresh"
PANEL_LANG = "panel:lang"
PANEL_HELP = "panel:help"
PANEL_PRIVACY = "panel:privacy"
PANEL_PLANS = "panel:plans"
AUTO_ON = "auto:on"  # "turn on automatic protection": the plans, or how to connect
PINNED = "pin:done"


def language_chooser() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=texts.LANG_NAMES[lang], callback_data=LANG_PREFIX + lang)]
            for lang in texts.LANGS
        ]
    )


def age_chooser(lang: str) -> InlineKeyboardMarkup:
    ranges = [
        InlineKeyboardButton(text=texts.age_label(code, lang), callback_data=AGE_PREFIX + code)
        for code in texts.AGE_RANGES
    ]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            ranges[:3],
            ranges[3:],
            [InlineKeyboardButton(text=t(lang, "BTN_SKIP"), callback_data=AGE_PREFIX + AGE_SKIP)],
        ]
    )


def _common_rows(lang: str) -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton(text=t(lang, "BTN_PRIVACY"), callback_data=PANEL_PRIVACY),
            InlineKeyboardButton(text=t(lang, "BTN_HELP"), callback_data=PANEL_HELP),
        ],
        [InlineKeyboardButton(text=texts.BTN_LANG, callback_data=PANEL_LANG)],
    ]


def add_to_group_url(bot_username: str) -> str:
    """Telegram's own "add to a group" dialog (https://core.telegram.org/api/links#group-bot-links). No admin
    rights are asked for: the bot only checks and warns, it never deletes anything."""
    return f"https://t.me/{bot_username}?startgroup=protect"


def group_button(lang: str, bot_username: str | None) -> list[InlineKeyboardButton]:
    if not bot_username:
        return []
    return [InlineKeyboardButton(text=t(lang, "BTN_GROUP"), url=add_to_group_url(bot_username))]


def auto_button(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t(lang, "BTN_AUTO"), callback_data=AUTO_ON)]])


def panel_home(lang: str, bot_username: str | None) -> InlineKeyboardMarkup:
    """Not connected: the two ways to be protected besides sending files to check."""
    rows = [[InlineKeyboardButton(text=t(lang, "BTN_AUTO"), callback_data=AUTO_ON)]]
    if group := group_button(lang, bot_username):
        rows.append(group)
    rows.extend(_common_rows(lang))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def panel_ready(lang: str, extend: bool = False, bot_username: str | None = None) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=t(lang, "BTN_REFRESH"), callback_data=PANEL_REFRESH)]]
    if group := group_button(lang, bot_username):
        rows.append(group)
    if extend:  # payments are set up: the subscription can be extended from the panel
        rows.append([InlineKeyboardButton(text=t(lang, "BTN_EXTEND"), callback_data=PANEL_PLANS)])
    rows.extend(_common_rows(lang))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def pin_done(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t(lang, "BTN_PINNED"), callback_data=PINNED)]])


def panel_connect(lang: str, with_settings_link: bool = True, ask_device: bool = False,
                  app_url: str | None = None) -> InlineKeyboardMarkup:
    from bot import guide

    rows = []
    if app_url:  # the mini app finds the device and Telegram version by itself
        rows.append([InlineKeyboardButton(text=t(lang, "BTN_HOW_TO"), web_app=WebAppInfo(url=app_url))])
    if ask_device and not app_url:  # no mini app: ask which app the user has
        rows.extend(guide.ask_rows(lang))
    elif ask_device:
        if with_settings_link:
            rows.append([InlineKeyboardButton(text=t(lang, "BTN_OPEN_SETTINGS"), url=SETTINGS_URL)])
    else:
        if with_settings_link:
            rows.append([InlineKeyboardButton(text=t(lang, "BTN_OPEN_SETTINGS"), url=SETTINGS_URL)])
        rows.extend(guide.help_rows(lang))
    rows.extend(_common_rows(lang))
    return InlineKeyboardMarkup(inline_keyboard=rows)

# How it works for users

The bot speaks Uzbek and Russian. Button labels below are the Uzbek ones, with a translation.

## First start

1. **/start → language** (🇺🇿 / 🇷🇺), asked once and saved. Until the user picks, Russian-language Telegram apps
   get Russian and everyone else Uzbek. `/language` changes it later. Sending a file to check works even before
   this step.
2. **Promo video** in that language (about 50 seconds, with a "⏭ Continue" button). It is uploaded to Telegram
   once and then reused by its `file_id`.
3. **Welcome, once**: a short privacy note ("Your messages are not kept. I only check files and links. A file
   is opened only while it is checked, then deleted.") and an optional one-tap age range question.
4. **The panel**: one card that always shows where the user is.

## The panel

| State | What the card shows | Buttons |
|---|---|---|
| Not connected | "Send me a file or link to check", free checks left this month | 🛡 Turn on automatic protection · 👥 Protect a group · 🔒 Privacy · ❓ Help |
| Connected | "🛡 Automatic protection is on", files and links checked, dangers found, protected groups, subscription end date | 🔄 Refresh · 👥 · ⭐ Extend · 🔒 · ❓ |
| Subscription ended | "⛔️ Automatic protection stopped" | ⭐ Extend |

Nothing is asked twice. Name, username and app language come with every Telegram update, so they are never
asked.

## Checking a file or link

The user sends or forwards a file, a link or a message with a link. The bot replies "🔎 Checking…" and edits
that message into the result:

- **Harmful**: what it is, why it is dangerous, and what to do if it was already opened.
- **Nothing found**: for links, with a reminder that a clean result is not a guarantee and that codes or card
  details should never be typed on a site opened from a message.

Without a subscription a user gets 3 free checks per calendar month. Photos without links are always free.

## Connecting automatic protection

Telegram doesn't tell a bot which device or app version someone uses, so the bot asks once:
📱 Android / 🍏 iPhone / 💻 Computer. The steps that follow:

- use the menu names of the user's Telegram app language (English or Russian), which may differ from the
  bot's language;
- come with a screen recording for Android (iPhone and desktop videos are planned);
- include "❓ I don't have this section", which explains that Chat Automation arrived in Telegram's May 2026
  update and links to the right store.

With a domain configured, a single "📲 How to connect" button opens a **Telegram Mini App** instead. It reads
the device and app version from `Telegram.WebApp`, warns when the app is too old to have Chat Automation, shows
the steps for that device, and reports the device back to the bot through signed `initData`.

Once connected, the bot answers "Connected!", shows the status card and asks **once** to pin its chat, with
steps for the user's device, so warnings don't get lost among other chats.

## Groups

The 👥 button opens Telegram's own "add to group" dialog (`t.me/<bot>?startgroup=protect`). The bot introduces
itself, says whether it can see files there, and from then on replies to harmful messages with a warning. For
the most dangerous types it adds "👮 Group admins: please delete this message". It never deletes anything.

## Plans and payments

- Plans: 3 months for 11 990 so'm, 6 months for 20 990 so'm. There is no free trial; the monthly free checks
  are the way to try the bot.
- The plans appear when a user asks for automatic protection, adds the bot to a group, connects without a
  subscription, or runs out of free checks.
- Ways to pay: Payme or Click card checkout (Uzcard, Humo), or a card-to-card transfer where the user sends a
  receipt and an admin taps ✅ or ❌.
- Reminders come 2 days before a subscription ends and when it ends.
- **Free mode**: when no payment method is configured on the server, prices are shown but everything is free.

## Admin commands

Admins (listed in `ADMIN_USER_IDS`) can give free use to family and testers: `/free ID`, `/unfree ID`,
`/freelist`. Users find their id with `/id`. `/support` and `/help` show the support account.

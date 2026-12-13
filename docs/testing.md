# Test report

**Latest run (2026-12-13): 323 passed, 1 skipped, in about 8 seconds on SQLite.** The same suite also runs on
PostgreSQL 16 when `TEST_DATABASE_URL` is set. The skipped test needs a real ClamAV daemon
(`CLAMD_TEST_ADDRESS=host:port`).

The tests are published in full. They import the closed-source modules, so they run only in the private
repository.

| File | Tests | What it checks |
|---|---:|---|
| [`test_dispatch.py`](../tests/test_dispatch.py) | 50 | End to end: raw Telegram updates go through the real aiogram dispatcher and handlers, with a fake Bot API that records every call. Covers language choice, welcome, panel, free-check quota, business connections, warnings in private chats, groups (warn only, privacy on and off, supergroup migration), connect guide per device, pin request, support. |
| [`test_threats.py`](../tests/test_threats.py) | 75 | The scan rules: what counts as a harmful file or link. Nothing is downloaded. Covers apps, disguised names, right-to-left tricks, programs, phishing pages, look-alike Telegram domains, punycode, hidden links, vote scams, bare IP links, and the safe cases that must not be flagged. |
| [`test_texts.py`](../tests/test_texts.py) | 149 | Every user-facing text in Uzbek and Russian. Covers same keys, same {placeholders}, valid Telegram HTML, the privacy note stays short and true. |
| [`test_payments.py`](../tests/test_payments.py) | 27 | Plans and payments. Covers Payme Merchant API and Click SHOP-API protocols (auth, signatures, amounts, cancellation and timeouts), card transfer with receipt approval, access only for paying users, reminders, /free, the shipped promo and guide videos. |
| [`test_inspector.py`](../tests/test_inspector.py) | 16 | The check pipeline with a fake ClamAV (plus one test against a real clamd, skipped without one). Covers the verdict cache and its expiry, the size limit, zip contents and password-protected archives, retries when clamd is down, and verdicts kept without file names. |
| [`test_webapp.py`](../tests/test_webapp.py) | 3 | The connect-guide Mini App. Covers the button, the page, its videos, and signed initData (forged data is refused). |
| [`test_deploy_scripts.py`](../tests/test_deploy_scripts.py) | 4 | The server scripts. Covers they parse, and SSH key handling can't lock the owner out. |

Counts include parametrized cases (for example, each text key in each language is its own case).

## How the tests work

- **No real Telegram.** A fake session replaces aiogram's HTTP client: it answers `getMe`, records every
  `sendMessage`, `sendVideo` or `editMessageText`, and the tests assert on those calls.
- **Real database.** Each test gets a fresh schema on SQLite (a temporary file) or PostgreSQL.
- **No real antivirus by default.** A fake clamd returns chosen verdicts, so retries, timeouts and archives can
  be tested.
- **Fast.** The whole suite runs in seconds, so it runs after every change.

## Test names

<details>
<summary><code>test_dispatch.py</code> (47 test functions)</summary>

- used update types
- language is asked once
- age can be skipped and is never asked again
- public birthday or earlier answer means no age question
- returning users start afresh but keep their age
- privacy command and button
- language can be changed
- unknown language falls back
- panel when connected
- panel before connecting and the free checks left
- auto protection button in free mode shows how to connect
- auto protection button without subscription shows the plans
- connect steps follow the telegram app language
- no such section offers the update for that device
- other device asks again
- guide video is sent when there is one
- one guide video can serve both languages
- refresh updates the card in place
- refresh after disconnecting shows the home card
- help button and command
- any other text gets an answer
- old buttons stop spinning
- buttons on inaccessible messages
- connecting shows the card and asks once to pin the chat
- pin steps for every device when unknown
- connecting without subscription shows the plans
- start saves profile
- start profile without birthday
- bot profile in both languages
- harmful file warning
- documents are scanned by the antivirus
- owner own files and ordinary messages are not checked
- edited messages are checked too
- without subscription nothing is checked and the owner is told once
- free ids need no subscription
- expired subscription pauses the card
- sending a file to check
- a harmful file suggests automatic protection
- checking links photos and media
- a big file or a busy antivirus
- three free checks a month without subscription
- a group is only warned nothing is deleted
- with group privacy on the bot asks to be an admin without rights
- with group privacy off admin changes are not announced
- removed from the group
- a group needs the adder s subscription
- group becoming a supergroup keeps its protection

</details>
<details>
<summary><code>test_threats.py</code> (17 test functions)</summary>

- harmful files
- ordinary files
- file name is shown in true order
- files are withheld links are not
- scan finds files in documents videos and captions
- lookalike sites
- ordinary links
- lookalike letters are shown as they really are
- links that download apps
- hidden and ip links
- hidden link in text link entity
- vote requests with outside links
- ordinary messages about voting
- vote button from an inline bot
- most serious threat wins
- link without entities is still checked
- program names are never links

</details>
<details>
<summary><code>test_texts.py</code> (8 test functions)</summary>

- every language has every text
- placeholders and html
- telegram length limits
- language guess
- no talk of servers
- every kind of threat is explained
- what to do after opening is said for dangerous kinds
- privacy promise stays true

</details>
<details>
<summary><code>test_payments.py</code> (27 test functions)</summary>

- video length is read from the file
- video is uploaded once then sent by file id
- welcome follows by itself when the video ends
- continue or text during the video brings the welcome once
- plans text numbers
- picking a plan gives payme and click links
- with click only the card buttons go to clicks card page
- free mode plan button just continues
- plans command and panel button
- support command
- support account by default
- reminder before the end and notice at the end once
- payme full payment
- payme errors
- payme cancel before payment and timeout
- click full payment
- click errors
- web endpoint pays and tells the user
- web endpoint off without settings
- card alone turns the paywall on and admins never pay
- transfer receipt goes to the admin and approval turns protection on
- rejected receipt tells the user
- a photo without a transfer is not a receipt
- admin gives and takes back free use
- free commands do nothing for others
- shipped promo videos can be read
- shipped guide video can be read

</details>
<details>
<summary><code>test_inspector.py</code> (16 test functions)</summary>

- clean document is scanned once then remembered
- clean verdicts expire after a day
- virus is found and remembered without the file name
- harmful names are not downloaded
- big files are checked by name only
- telegram refusing a file
- app packed in a zip
- password protected archive is suspicious
- virus beats a suspicious link in the caption
- antivirus down tries again then gives up
- antivirus turned off
- old verdicts are forgotten
- links
- what is worth checking
- clamd client
- real clamav

</details>
<details>
<summary><code>test_webapp.py</code> (3 test functions)</summary>

- connect panel opens the mini app when there is a domain
- page media and report
- page config is safe inside the script

</details>
<details>
<summary><code>test_deploy_scripts.py</code> (4 test functions)</summary>

- scripts parse
- key from windows is added once
- private key upload is deleted not added
- password login stays on without a key

</details>

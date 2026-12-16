# Solana Memecoin Alert Bot

Scans new and low-cap Solana tokens, scores them with the Narrative + Momentum
framework (on-chain data only), and posts the **contract address** of promising
coins to your Telegram group. **It never trades and holds no wallet keys.**

## How it picks coins
1. **Discover**: DexScreener (latest profiles, boosts) and GeckoTerminal (new / trending pools). All free, no keys.
2. **Market filters**: market cap $10K to $2M, liquidity, exit liquidity, token age.
3. **Hard blocks** (no alert, whatever the score): mint or freeze authority active, flagged rugged,
   dev > 10%, single holder > 3% (pool / bonding-curve accounts excluded), bundled/insider supply >= 40%,
   LP not locked (not applied to pump.fun bonding-curve tokens), transfer fee, RugCheck rug/honeypot flags,
   missing RugCheck data (retried, never assumed safe).
4. **Score /100**: legitimacy 25, momentum 20, liquidity 5. Narrative (30) and community (20) need social
   data this bot does not use, so they show **N/A**; the 50 available points are scaled to 100.
5. **Tiers**: 70+ Trade alert (85+ "Strong"), 55-69 Watchlist, below 55 nothing.
   A Trade alert also needs a confirmed setup: **⚡ SCALP**, **🏃 RUNNER**, or both. High score with no setup is sent as Watchlist.
6. **Anti-spam**: one alert per coin; re-alert only on a tier upgrade, a score jump of 10+, or a new momentum surge
   after 1h. Hard cap of `MAX_ALERTS_PER_HOUR` (best candidates first, the rest wait).
7. **Tracking**: every alert is followed at 5m / 1h / 6h / 24h (return vs alert price, peak, worst drawdown,
   collapse detection). A **daily summary** goes to the group at `SUMMARY_HOUR_UTC`.

Known limits: bundle % is RugCheck's insider/bundle data, not a full on-chain bundle trace; volume can be wash traded;
RUNNER is an on-chain proxy for sustained interest, not a narrative judgement. Always check the coin yourself.

## Group commands and scans
| Command | What it does |
|---|---|
| `/pnl <contract>` | PnL flex card (image) for a coin scanned in this group. Also works as a reply to a message containing the contract. |
| `/ga` | Leaderboard of the group's scanned tokens, ranked by gain since first scan. |
| `/ga 7d` | Same, only tokens first scanned in the last 7 days (`24h`, `7d`, `30d`, `all`). |
| `/ga me` | Only the tokens you scanned first (works with a window too: `/ga me 7d`). |
| `/hr` | Group hit rate: how often scanned tokens actually pumped (also `/hr 7d`, `/hr me`). |
| `/help` | Lists the commands. |

- **Auto-scan:** paste a Solana contract address in the group and the bot replies with a scan (market data, holders,
  safety rules, score). Coins that fail the safety rules are still shown, with the reasons.
- **First-scan tracking:** the first person to scan a coin in each group is recorded (per group). Later scans never
  replace it. The bot's own alerts count as first scans by "Bot" (`BOT_ALERTS_COUNT_AS_SCANS=false` to disable).
- **Gain** = market cap now / market cap at first scan. The leaderboard ranks by peak gain by default
  (`LEADERBOARD_SORT=current` ranks by current gain). A peak only counts while liquidity is at least `MOON_MIN_LIQUIDITY_USD`.
- **Hit** = peaked at `HIT_MULTIPLE` (default 2x) or more. Scans younger than `HR_MIN_AGE_MINUTES` (60) are not counted yet.
- **Moon alerts:** when a scanned coin reaches 5x (then 10x, 25x, 50x, 100x; set `MOON_MULTIPLES=5` for 5x only),
  the group gets a ping with a flex card. Scans are tracked for `SCAN_TRACK_DAYS` (30).

## Deploy on Railway
1. Create a new GitHub repo and upload everything in this folder (the `.env` file is never uploaded).
2. Railway: **New Project > Deploy from GitHub repo**.
3. **Add a Volume** to the service, mount path `/data` (this keeps alert history and performance stats across deploys).
4. **Variables**: set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_IDS`. Everything else is optional (see `.env.example`).
5. Deploy. The group receives a "bot started" message, then alerts.

### Telegram setup
- Create a bot with @BotFather, copy the token.
- Add the bot to your group and send any message in the group.
- Open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id` (starts with `-100`).
- Several chats: `TELEGRAM_CHAT_IDS=-100111...,-100222...`

### Required for auto-scan: turn off bot privacy mode
Telegram bots only see commands in groups by default. In @BotFather send `/setprivacy`, pick your bot, choose **Disable**,
then remove the bot from the group and add it again. Without this, pasted contract addresses are not seen
(commands such as `/pnl` still work).

### Who can use the bot
Commands and auto-scan work in the chats listed in `TELEGRAM_CHAT_IDS` (these also receive the scanner alerts) and in
`COMMAND_CHAT_IDS` (extra groups that only get commands, scans and moon alerts). In a private chat the bot answers only
the Telegram user ids in `ADMIN_USER_IDS`. Run only one copy of the bot per token: two copies polling at once conflict.

### Safe first run
Set `DRY_RUN=true` first: alerts are printed in the Railway logs instead of sent, so you can check behaviour.

## Develop / test
```
pip install -r requirements-dev.txt
python -m pytest -q
python main.py          # needs env vars, or DRY_RUN=true
```

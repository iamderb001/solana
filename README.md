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

### Safe first run
Set `DRY_RUN=true` first: alerts are printed in the Railway logs instead of sent, so you can check behaviour.

## Develop / test
```
pip install -r requirements-dev.txt
python -m pytest -q
python main.py          # needs env vars, or DRY_RUN=true
```

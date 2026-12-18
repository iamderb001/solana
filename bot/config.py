"""All settings come from environment variables (Railway Variables)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    v = os.getenv(name)
    return default if v is None or v.strip() == "" else v.strip()


def _f(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return float(default)


def _i(name: str, default: int) -> int:
    try:
        return int(float(_env(name, str(default))))
    except ValueError:
        return int(default)


def _b(name: str, default: bool) -> bool:
    return _env(name, "true" if default else "false").lower() in ("1", "true", "yes", "on")


def _list(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in _env(name, default).split(",") if x.strip()]


def _data_dir() -> str:
    explicit = os.getenv("DATA_DIR")
    if explicit and explicit.strip():
        return explicit.strip()  # created on start if missing
    for cand in (os.getenv("RAILWAY_VOLUME_MOUNT_PATH"), "/data"):
        if cand and os.path.isdir(cand) and os.access(cand, os.W_OK):
            return cand
    return os.path.join(os.getcwd(), "data")


@dataclass
class Config:
    # --- Telegram ---
    telegram_token: str = ""
    telegram_chat_ids: list[str] = field(default_factory=list)
    dry_run: bool = False  # log alerts instead of sending

    # --- Storage ---
    data_dir: str = "data"

    # --- Scanning ---
    scan_interval: float = 30.0
    recheck_seconds: int = 60
    max_eval_per_cycle: int = 600
    max_active_candidates: int = 1500
    min_token_age_minutes: float = 5.0
    max_token_age_hours: float = 168.0
    prune_low_mcap_after_hours: float = 6.0

    # --- Market-cap range (USD) ---
    min_mcap: float = 10_000.0
    max_mcap: float = 2_000_000.0
    outside_range_mode: str = "block"  # block | flag

    # --- Liquidity / exit ---
    min_liquidity: float = 5_000.0
    min_liq_mcap_ratio: float = 0.05

    # --- Hard security blocks ---
    max_dev_pct: float = 10.0
    max_single_holder_pct: float = 3.0
    max_bundle_pct: float = 40.0
    min_lp_locked_pct: float = 80.0
    lp_exempt_dexes: list[str] = field(default_factory=lambda: ["pumpfun"])
    max_transfer_fee_pct: float = 5.0
    extra_exclude_holders: list[str] = field(default_factory=list)

    # --- Score tiers (0-100, scaled from on-chain-only points) ---
    trade_min_score: float = 70.0
    strong_min_score: float = 85.0
    watchlist_min_score: float = 55.0
    prefilter_min_market_points: float = 8.0

    # --- Strategy A: SCALP ---
    scalp_min_accel: float = 1.5
    scalp_min_m5_buy_ratio: float = 0.55
    scalp_min_m5_txns: int = 10
    scalp_max_h1_change: float = 150.0

    # --- Strategy B: RUNNER (on-chain proxy; narrative is not available) ---
    runner_min_age_minutes: float = 30.0
    runner_min_h6_txns: int = 300
    runner_min_holders: int = 150
    runner_min_legit_fraction: float = 0.7
    runner_max_top10_pct: float = 35.0

    # --- Alert behaviour ---
    max_alerts_per_hour: int = 10
    realert_score_jump: float = 10.0
    realert_cooldown_minutes: float = 60.0
    realert_surge_accel: float = 3.0

    # --- RugCheck ---
    rugcheck_cache_minutes: float = 10.0
    rugcheck_concurrency: int = 2
    rugcheck_min_interval: float = 0.6
    security_retry_seconds: int = 120
    security_max_strikes: int = 6
    blocked_recheck_seconds: int = 300

    # --- Performance tracking ---
    track_interval: float = 45.0
    checkpoints_minutes: list[int] = field(default_factory=lambda: [5, 60, 360, 1440])
    summary_hour_utc: int = 20

    # --- Group commands, scans, flex cards ---
    command_chat_ids: list[str] = field(default_factory=list)   # extra chats where commands / auto-scan work
    admin_user_ids: list[str] = field(default_factory=list)     # may use the bot in private chat
    auto_scan: bool = True
    scan_user_cooldown: float = 5.0
    max_cas_per_message: int = 3
    bot_alerts_count_as_scans: bool = True
    moon_multiples: list[float] = field(default_factory=lambda: [5.0, 10.0, 25.0, 50.0, 100.0])
    moon_min_liquidity: float = 3_000.0
    hit_multiple: float = 2.0
    hr_min_age_minutes: float = 60.0
    leaderboard_size: int = 10
    leaderboard_sort: str = "peak"  # peak | current
    scan_track_days: float = 30.0
    monitor_interval: float = 60.0
    bot_handle: str = ""

    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> "Config":
        chat_ids = _list("TELEGRAM_CHAT_IDS") or _list("TELEGRAM_CHAT_ID")
        cps = sorted({int(x) for x in _list("TRACK_CHECKPOINTS_MINUTES", "5,60,360,1440") if x.isdigit()})
        mode = _env("OUTSIDE_RANGE_MODE", "block").lower()
        return cls(
            telegram_token=_env("TELEGRAM_BOT_TOKEN"),
            telegram_chat_ids=chat_ids,
            dry_run=_b("DRY_RUN", False),
            data_dir=_data_dir(),
            scan_interval=_f("SCAN_INTERVAL_SECONDS", 30),
            recheck_seconds=_i("RECHECK_SECONDS", 60),
            max_eval_per_cycle=_i("MAX_EVAL_PER_CYCLE", 600),
            max_active_candidates=_i("MAX_ACTIVE_CANDIDATES", 1500),
            min_token_age_minutes=_f("MIN_TOKEN_AGE_MINUTES", 5),
            max_token_age_hours=_f("MAX_TOKEN_AGE_HOURS", 168),
            prune_low_mcap_after_hours=_f("PRUNE_LOW_MCAP_AFTER_HOURS", 6),
            min_mcap=_f("MIN_MCAP_USD", 10_000),
            max_mcap=_f("MAX_MCAP_USD", 2_000_000),
            outside_range_mode=mode if mode in ("block", "flag") else "block",
            min_liquidity=_f("MIN_LIQUIDITY_USD", 5_000),
            min_liq_mcap_ratio=_f("MIN_LIQ_MCAP_RATIO", 0.05),
            max_dev_pct=_f("MAX_DEV_PCT", 10),
            max_single_holder_pct=_f("MAX_SINGLE_HOLDER_PCT", 3),
            max_bundle_pct=_f("MAX_BUNDLE_PCT", 40),
            min_lp_locked_pct=_f("MIN_LP_LOCKED_PCT", 80),
            lp_exempt_dexes=[x.lower() for x in _list("LP_EXEMPT_DEXES", "pumpfun")],
            max_transfer_fee_pct=_f("MAX_TRANSFER_FEE_PCT", 5),
            extra_exclude_holders=_list("EXTRA_EXCLUDE_HOLDERS"),
            trade_min_score=_f("TRADE_MIN_SCORE", 70),
            strong_min_score=_f("STRONG_MIN_SCORE", 85),
            watchlist_min_score=_f("WATCHLIST_MIN_SCORE", 55),
            prefilter_min_market_points=_f("PREFILTER_MIN_MARKET_POINTS", 8),
            scalp_min_accel=_f("SCALP_MIN_ACCEL", 1.5),
            scalp_min_m5_buy_ratio=_f("SCALP_MIN_M5_BUY_RATIO", 0.55),
            scalp_min_m5_txns=_i("SCALP_MIN_M5_TXNS", 10),
            scalp_max_h1_change=_f("SCALP_MAX_H1_CHANGE", 150),
            runner_min_age_minutes=_f("RUNNER_MIN_AGE_MINUTES", 30),
            runner_min_h6_txns=_i("RUNNER_MIN_H6_TXNS", 300),
            runner_min_holders=_i("RUNNER_MIN_HOLDERS", 150),
            runner_min_legit_fraction=_f("RUNNER_MIN_LEGIT_FRACTION", 0.7),
            runner_max_top10_pct=_f("RUNNER_MAX_TOP10_PCT", 35),
            max_alerts_per_hour=_i("MAX_ALERTS_PER_HOUR", 10),
            realert_score_jump=_f("REALERT_SCORE_JUMP", 10),
            realert_cooldown_minutes=_f("REALERT_COOLDOWN_MINUTES", 60),
            realert_surge_accel=_f("REALERT_SURGE_ACCEL", 3.0),
            rugcheck_cache_minutes=_f("RUGCHECK_CACHE_MINUTES", 10),
            rugcheck_concurrency=_i("RUGCHECK_CONCURRENCY", 2),
            rugcheck_min_interval=_f("RUGCHECK_MIN_INTERVAL", 0.6),
            security_retry_seconds=_i("SECURITY_RETRY_SECONDS", 120),
            security_max_strikes=_i("SECURITY_MAX_STRIKES", 6),
            blocked_recheck_seconds=_i("BLOCKED_RECHECK_SECONDS", 300),
            track_interval=_f("TRACK_INTERVAL_SECONDS", 45),
            checkpoints_minutes=cps or [5, 60, 360, 1440],
            summary_hour_utc=_i("SUMMARY_HOUR_UTC", 20) % 24,
            command_chat_ids=_list("COMMAND_CHAT_IDS"),
            admin_user_ids=_list("ADMIN_USER_IDS"),
            auto_scan=_b("AUTO_SCAN", True),
            scan_user_cooldown=_f("SCAN_USER_COOLDOWN_SECONDS", 5),
            max_cas_per_message=_i("MAX_CAS_PER_MESSAGE", 3),
            bot_alerts_count_as_scans=_b("BOT_ALERTS_COUNT_AS_SCANS", True),
            moon_multiples=sorted({float(x) for x in _list("MOON_MULTIPLES", "5,10,25,50,100")
                                   if x.replace(".", "", 1).isdigit()}) or [5.0],
            moon_min_liquidity=_f("MOON_MIN_LIQUIDITY_USD", 3_000),
            hit_multiple=_f("HIT_MULTIPLE", 2.0),
            hr_min_age_minutes=_f("HR_MIN_AGE_MINUTES", 60),
            leaderboard_size=_i("LEADERBOARD_SIZE", 10),
            leaderboard_sort="current" if _env("LEADERBOARD_SORT", "peak").lower() == "current" else "peak",
            scan_track_days=_f("SCAN_TRACK_DAYS", 30),
            monitor_interval=_f("MONITOR_INTERVAL_SECONDS", 60),
            bot_handle=_env("BOT_HANDLE"),
            log_level=_env("LOG_LEVEL", "INFO").upper(),
        )

    @property
    def allowed_chat_ids(self) -> set[str]:
        return set(self.telegram_chat_ids) | set(self.command_chat_ids)

    def problems(self) -> list[str]:
        out = []
        if not self.dry_run:
            if not self.telegram_token:
                out.append("TELEGRAM_BOT_TOKEN is not set")
            if not self.telegram_chat_ids:
                out.append("TELEGRAM_CHAT_IDS is not set (group chat id, e.g. -1001234567890)")
        if self.min_mcap >= self.max_mcap:
            out.append("MIN_MCAP_USD must be lower than MAX_MCAP_USD")
        return out

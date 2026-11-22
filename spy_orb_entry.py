#!/usr/bin/env python3
"""
SPY Opening Range Breakout - Entry Scanner
Detects opening range breakouts and enters positions

Runs every minute from 9:30-11:00 AM ET via cron with --once flag
"""

import sys
import os
import json
import argparse
from datetime import datetime, timezone, timedelta
from pathlib import Path
import fcntl
from dotenv import load_dotenv

try:
    from alpaca.trading.client import TradingClient
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.data.requests import StockBarsRequest, StockLatestBarRequest
    from alpaca.data.timeframe import TimeFrame
    from alpaca.trading.requests import MarketOrderRequest
    from alpaca.trading.enums import OrderSide, TimeInForce
except ImportError:
    print(f"[{datetime.now()}] ERROR: alpaca-py not installed. Run: pip install alpaca-py")
    sys.exit(1)


# Load environment variables
load_dotenv()

# Configuration
ALPACA_API_KEY = os.getenv('ALPACA_API_KEY')
ALPACA_SECRET_KEY = os.getenv('ALPACA_SECRET_KEY')
SPY_ORB_ENABLED = os.getenv('SPY_ORB_ENABLED', 'true').lower() == 'true'
MAX_DAILY_LOSS = float(os.getenv('SPY_ORB_MAX_DAILY_LOSS', '200.00'))
MAX_POSITION_SIZE = float(os.getenv('SPY_ORB_MAX_POSITION_SIZE', '5000.00'))
STATE_FILE = Path(__file__).parent / 'spy_orb_state.json'

# Market hours (ET times in UTC)
MARKET_OPEN_HOUR = 13  # 9:30 AM ET = 13:30 UTC
MARKET_OPEN_MINUTE = 30
ORB_END_HOUR = 13  # 9:45 AM ET = 13:45 UTC
ORB_END_MINUTE = 45
ENTRY_WINDOW_END_HOUR = 15  # 11:00 AM ET = 15:00 UTC


def log(message):
    """Simple timestamped logging to stdout"""
    print(f"[{datetime.now()}] {message}")


def load_state():
    """Load state file with file locking"""
    if not STATE_FILE.exists():
        return {
            'date': datetime.now().strftime('%Y-%m-%d'),
            'opening_range': {},
            'position': {},
            'daily_pnl': 0.0,
            'trades_today': 0,
            'daily_loss_limit': MAX_DAILY_LOSS,
            'position_size_limit': MAX_POSITION_SIZE
        }

    try:
        with open(STATE_FILE, 'r') as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)
            state = json.load(f)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)

            # Reset state if new day
            today = datetime.now().strftime('%Y-%m-%d')
            if state.get('date') != today:
                log(f"New trading day: {today}, resetting state")
                state = {
                    'date': today,
                    'opening_range': {},
                    'position': {},
                    'daily_pnl': 0.0,
                    'trades_today': 0,
                    'daily_loss_limit': MAX_DAILY_LOSS,
                    'position_size_limit': MAX_POSITION_SIZE
                }

            return state
    except Exception as e:
        log(f"ERROR loading state file: {e}")
        return {
            'date': datetime.now().strftime('%Y-%m-%d'),
            'opening_range': {},
            'position': {},
            'daily_pnl': 0.0,
            'trades_today': 0,
            'daily_loss_limit': MAX_DAILY_LOSS,
            'position_size_limit': MAX_POSITION_SIZE
        }


def save_state(state):
    """Save state file with atomic write and file locking"""
    try:
        temp_file = STATE_FILE.with_suffix('.tmp')
        with open(temp_file, 'w') as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            json.dump(state, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)

        # Atomic rename
        temp_file.replace(STATE_FILE)
    except Exception as e:
        log(f"ERROR saving state file: {e}")


def calculate_opening_range(trading_client, data_client):
    """Calculate opening range from first 15 minutes (9:30-9:45 AM ET)"""
    try:
        # Get 1-minute bars from 9:30-9:45 AM ET (13:30-13:45 UTC)
        now = datetime.now(timezone.utc)
        start_time = now.replace(hour=MARKET_OPEN_HOUR, minute=MARKET_OPEN_MINUTE, second=0, microsecond=0)
        end_time = now.replace(hour=ORB_END_HOUR, minute=ORB_END_MINUTE, second=0, microsecond=0)

        request = StockBarsRequest(
            symbol_or_symbols='SPY',
            timeframe=TimeFrame.Minute,
            start=start_time,
            end=end_time
        )

        bars_response = data_client.get_stock_bars(request)
        bars = bars_response['SPY']

        if len(bars) < 15:
            log(f"Insufficient bars for opening range: {len(bars)}/15")
            return None, None

        # Calculate range from first 15 bars
        range_high = max(bar.high for bar in bars[:15])
        range_low = min(bar.low for bar in bars[:15])

        log(f"Opening range calculated: HIGH={range_high:.2f}, LOW={range_low:.2f}")
        return range_high, range_low

    except Exception as e:
        log(f"ERROR calculating opening range: {e}")
        return None, None


def check_entry_signal(data_client, range_high):
    """Check if 5-min bar closed above opening range high"""
    try:
        # Get latest 5-minute bar
        now = datetime.now(timezone.utc)
        start_time = now - timedelta(minutes=10)  # Look back 10 minutes to ensure we get latest bar

        request = StockBarsRequest(
            symbol_or_symbols='SPY',
            timeframe=TimeFrame(5, 'Min'),
            start=start_time,
            end=now
        )

        bars_response = data_client.get_stock_bars(request)
        bars = bars_response['SPY']

        if not bars:
            log("No 5-min bars available")
            return False, None

        latest_bar = bars[-1]
        close_price = latest_bar.close

        log(f"Latest 5-min close: {close_price:.2f}, Range high: {range_high:.2f}")

        if close_price > range_high:
            log(f"ENTRY SIGNAL: 5-min close ({close_price:.2f}) > range high ({range_high:.2f})")
            return True, close_price

        return False, close_price

    except Exception as e:
        log(f"ERROR checking entry signal: {e}")
        return False, None


def submit_entry_order(trading_client, entry_price, range_high, range_low, state, dry_run=False):
    """Submit market order to enter SPY position"""
    try:
        # Calculate position size
        qty = int(MAX_POSITION_SIZE / entry_price)

        if qty <= 0:
            log(f"ERROR: Invalid quantity {qty}")
            return False

        # Calculate stop and target
        stop_price = (range_high + range_low) / 2
        risk_per_share = entry_price - stop_price
        target_price = entry_price + risk_per_share  # 1R target

        log(f"Order details: QTY={qty}, ENTRY=${entry_price:.2f}, STOP=${stop_price:.2f}, TARGET=${target_price:.2f}")

        if dry_run:
            log("DRY RUN: Would submit market order for SPY")
            return True

        # Submit market order
        order_request = MarketOrderRequest(
            symbol='SPY',
            qty=qty,
            side=OrderSide.BUY,
            time_in_force=TimeInForce.DAY
        )

        order = trading_client.submit_order(order_request)
        log(f"Order submitted: ID={order.id}, STATUS={order.status}")

        # Update state with position details
        state['position'] = {
            'symbol': 'SPY',
            'side': 'long',
            'qty': qty,
            'entry_price': entry_price,
            'entry_time': datetime.now(timezone.utc).isoformat(),
            'stop_price': stop_price,
            'target_price': target_price,
            'order_id': order.id
        }
        state['trades_today'] += 1

        return True

    except Exception as e:
        log(f"ERROR submitting order: {e}")
        return False


def main():
    """Main entry scanner logic"""
    parser = argparse.ArgumentParser(description='SPY ORB Entry Scanner')
    parser.add_argument('--once', action='store_true', help='Run once and exit (for cron)')
    parser.add_argument('--dry-run', action='store_true', help='Dry run mode (no actual orders)')
    args = parser.parse_args()

    log("=" * 60)
    log("SPY ORB ENTRY SCANNER START")

    # Check if enabled
    if not SPY_ORB_ENABLED:
        log("SPY ORB trading is DISABLED (check .env)")
        return 0

    # Check credentials
    if not ALPACA_API_KEY or not ALPACA_SECRET_KEY:
        log("ERROR: Alpaca credentials not configured in .env")
        return 1

    try:
        # Initialize Alpaca clients
        trading_client = TradingClient(
            api_key=ALPACA_API_KEY,
            secret_key=ALPACA_SECRET_KEY,
            paper=True
        )

        data_client = StockHistoricalDataClient(
            api_key=ALPACA_API_KEY,
            secret_key=ALPACA_SECRET_KEY
        )

        # Check market hours
        clock = trading_client.get_clock()
        if not clock.is_open:
            log("Market is CLOSED")
            return 0

        log(f"Market is OPEN (closes at {clock.next_close})")

        # Load state
        state = load_state()

        # Check if already in position
        if state.get('position') and state['position'].get('qty', 0) > 0:
            log("Already in position, skipping entry logic")
            return 0

        # Check daily loss limit
        daily_pnl = state.get('daily_pnl', 0.0)
        if abs(daily_pnl) >= MAX_DAILY_LOSS:
            log(f"Daily loss limit reached: ${abs(daily_pnl):.2f} >= ${MAX_DAILY_LOSS:.2f}")
            return 0

        log(f"Daily PnL: ${daily_pnl:.2f} / ${MAX_DAILY_LOSS:.2f} limit")

        # Get current time
        now = datetime.now(timezone.utc)
        current_minute = now.hour * 60 + now.minute
        orb_end_minute = ORB_END_HOUR * 60 + ORB_END_MINUTE
        entry_window_end_minute = ENTRY_WINDOW_END_HOUR * 60

        # Phase 1: Before 9:45 AM ET - Calculate opening range
        if current_minute < orb_end_minute:
            log("Pre-9:45 AM ET: Too early for entry logic")
            return 0

        # Phase 2: After 9:45 AM ET - Check for entry signal
        if current_minute >= orb_end_minute and current_minute < entry_window_end_minute:
            # Calculate or retrieve opening range
            if not state.get('opening_range') or not state['opening_range'].get('high'):
                log("Calculating opening range...")
                range_high, range_low = calculate_opening_range(trading_client, data_client)

                if range_high is None or range_low is None:
                    log("Failed to calculate opening range")
                    return 1

                state['opening_range'] = {
                    'high': range_high,
                    'low': range_low,
                    'calculated_at': datetime.now(timezone.utc).isoformat()
                }
                save_state(state)
            else:
                range_high = state['opening_range']['high']
                range_low = state['opening_range']['low']
                log(f"Using cached opening range: HIGH={range_high:.2f}, LOW={range_low:.2f}")

            # Check for entry signal
            signal, current_price = check_entry_signal(data_client, range_high)

            if signal and current_price:
                log("ENTRY SIGNAL DETECTED - Submitting order")
                success = submit_entry_order(
                    trading_client,
                    current_price,
                    range_high,
                    range_low,
                    state,
                    dry_run=args.dry_run
                )

                if success:
                    save_state(state)
                    log("Entry order submitted successfully")
                else:
                    log("Failed to submit entry order")
                    return 1
            else:
                log("No entry signal detected")
        else:
            log(f"Outside entry window (after 11:00 AM ET)")

        log("SPY ORB ENTRY SCANNER COMPLETE")
        return 0

    except Exception as e:
        log(f"FATAL ERROR: {e}")
        import traceback
        log(traceback.format_exc())
        return 1


if __name__ == '__main__':
    sys.exit(main())

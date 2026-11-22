#!/usr/bin/env python3
"""
SPY Opening Range Breakout - End of Day Closer
Flattens all positions at 3:45 PM ET and archives daily state

Runs at 3:45 PM ET via cron with --once flag
"""

import sys
import os
import json
import argparse
from datetime import datetime, timezone
from pathlib import Path
import fcntl
import shutil
from dotenv import load_dotenv

try:
    from alpaca.trading.client import TradingClient
    from alpaca.trading.requests import MarketOrderRequest, ClosePositionRequest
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
STATE_FILE = Path(__file__).parent / 'spy_orb_state.json'
ARCHIVE_DIR = Path(__file__).parent / 'archives'


def log(message):
    """Simple timestamped logging to stdout"""
    print(f"[{datetime.now()}] {message}")


def load_state():
    """Load state file with file locking"""
    if not STATE_FILE.exists():
        return None

    try:
        with open(STATE_FILE, 'r') as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)
            state = json.load(f)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            return state
    except Exception as e:
        log(f"ERROR loading state file: {e}")
        return None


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


def archive_daily_state(state):
    """Archive state file for audit trail"""
    try:
        # Create archive directory if it doesn't exist
        ARCHIVE_DIR.mkdir(exist_ok=True)

        date_str = state.get('date', datetime.now().strftime('%Y-%m-%d'))
        archive_file = ARCHIVE_DIR / f"spy_orb_state_{date_str}.json"

        with open(archive_file, 'w') as f:
            json.dump(state, f, indent=2)

        log(f"Daily state archived to: {archive_file}")

    except Exception as e:
        log(f"ERROR archiving state: {e}")


def close_all_positions(trading_client, state, dry_run=False):
    """Close all open SPY positions"""
    closed_positions = []

    try:
        # Get all open positions from broker (source of truth)
        positions = trading_client.get_all_positions()

        spy_positions = [p for p in positions if p.symbol == 'SPY']

        if not spy_positions:
            log("No open SPY positions to close")
            return closed_positions

        for position in spy_positions:
            qty = int(position.qty)
            current_price = float(position.current_price)
            avg_entry = float(position.avg_entry_price)
            unrealized_pnl = float(position.unrealized_pl)

            log(f"Found open position: QTY={qty}, ENTRY=${avg_entry:.2f}, CURRENT=${current_price:.2f}, UNREALIZED_PNL=${unrealized_pnl:.2f}")

            if dry_run:
                log("DRY RUN: Would close position")
                closed_positions.append({
                    'symbol': 'SPY',
                    'qty': qty,
                    'entry': avg_entry,
                    'exit': current_price,
                    'pnl': unrealized_pnl
                })
                continue

            # Submit market order to close
            order_request = MarketOrderRequest(
                symbol='SPY',
                qty=qty,
                side=OrderSide.SELL,
                time_in_force=TimeInForce.DAY
            )

            order = trading_client.submit_order(order_request)
            log(f"EOD close order submitted: ID={order.id}, STATUS={order.status}")

            # Update daily PnL
            if state:
                state['daily_pnl'] += unrealized_pnl

            closed_positions.append({
                'symbol': 'SPY',
                'qty': qty,
                'entry': avg_entry,
                'exit': current_price,
                'pnl': unrealized_pnl,
                'order_id': order.id
            })

        return closed_positions

    except Exception as e:
        log(f"ERROR closing positions: {e}")
        return closed_positions


def main():
    """Main EOD closer logic"""
    parser = argparse.ArgumentParser(description='SPY ORB End of Day Closer')
    parser.add_argument('--once', action='store_true', help='Run once and exit (for cron)')
    parser.add_argument('--dry-run', action='store_true', help='Dry run mode (no actual orders)')
    args = parser.parse_args()

    log("=" * 60)
    log("SPY ORB END OF DAY CLOSER START")

    # Check if enabled
    if not SPY_ORB_ENABLED:
        log("SPY ORB trading is DISABLED (check .env)")
        return 0

    # Check credentials
    if not ALPACA_API_KEY or not ALPACA_SECRET_KEY:
        log("ERROR: Alpaca credentials not configured in .env")
        return 1

    try:
        # Initialize Alpaca client
        trading_client = TradingClient(
            api_key=ALPACA_API_KEY,
            secret_key=ALPACA_SECRET_KEY,
            paper=True
        )

        # Check market hours
        clock = trading_client.get_clock()
        log(f"Market status: {'OPEN' if clock.is_open else 'CLOSED'} (next close: {clock.next_close})")

        # Load state (may be None if file doesn't exist)
        state = load_state()

        if state is None:
            log("No state file found, creating new state")
            state = {
                'date': datetime.now().strftime('%Y-%m-%d'),
                'opening_range': {},
                'position': {},
                'daily_pnl': 0.0,
                'trades_today': 0
            }

        # Close all open positions (queries broker directly for safety)
        closed_positions = close_all_positions(trading_client, state, dry_run=args.dry_run)

        if closed_positions:
            log(f"Closed {len(closed_positions)} position(s)")
            for pos in closed_positions:
                log(f"  - {pos['symbol']}: QTY={pos['qty']}, PnL=${pos['pnl']:.2f}")
        else:
            log("No positions to close")

        # Clear position from state
        if state.get('position'):
            state['position'] = {}

        # Archive daily state
        if not args.dry_run:
            archive_daily_state(state)

        # Save final state
        save_state(state)

        # Log final daily summary
        daily_pnl = state.get('daily_pnl', 0.0)
        trades_today = state.get('trades_today', 0)

        log("=" * 60)
        log("DAILY SUMMARY")
        log(f"Date: {state.get('date')}")
        log(f"Trades: {trades_today}")
        log(f"Daily PnL: ${daily_pnl:.2f}")
        log(f"Opening Range: HIGH={state.get('opening_range', {}).get('high', 'N/A')}, LOW={state.get('opening_range', {}).get('low', 'N/A')}")
        log("=" * 60)

        log("SPY ORB END OF DAY CLOSER COMPLETE")
        return 0

    except Exception as e:
        log(f"FATAL ERROR: {e}")
        import traceback
        log(traceback.format_exc())
        return 1


if __name__ == '__main__':
    sys.exit(main())

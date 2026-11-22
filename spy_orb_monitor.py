#!/usr/bin/env python3
"""
SPY Opening Range Breakout - Position Monitor
Monitors open positions and executes exits (stop/target)

Runs every minute from 9:50 AM - 3:55 PM ET via cron with --once flag
"""

import sys
import os
import json
import argparse
from datetime import datetime, timezone
from pathlib import Path
import fcntl
from dotenv import load_dotenv

try:
    from alpaca.trading.client import TradingClient
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.data.requests import StockLatestQuoteRequest
    from alpaca.trading.requests import MarketOrderRequest
    from alpaca.trading.enums import OrderSide, TimeInForce, QueryOrderStatus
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


def get_current_price(trading_client):
    """Get current SPY price from last trade"""
    try:
        # Get latest quote
        request = StockLatestQuoteRequest(symbol_or_symbols='SPY')
        quotes = trading_client.get_stock_latest_quote(request)

        if 'SPY' not in quotes:
            log("ERROR: No quote data for SPY")
            return None

        quote = quotes['SPY']
        # Use mid-point of bid/ask for more accurate price
        current_price = (quote.bid_price + quote.ask_price) / 2

        log(f"Current SPY price: ${current_price:.2f} (bid={quote.bid_price:.2f}, ask={quote.ask_price:.2f})")
        return current_price

    except Exception as e:
        log(f"ERROR getting current price: {e}")
        # Fallback: try to get last trade from positions
        try:
            positions = trading_client.get_all_positions()
            for pos in positions:
                if pos.symbol == 'SPY':
                    return float(pos.current_price)
        except:
            pass
        return None


def submit_exit_order(trading_client, position, exit_reason, current_price, state, dry_run=False):
    """Submit market order to close position"""
    try:
        qty = position['qty']
        entry_price = position['entry_price']

        # Calculate realized PnL
        pnl = (current_price - entry_price) * qty

        log(f"EXIT ORDER: Reason={exit_reason}, QTY={qty}, ENTRY=${entry_price:.2f}, EXIT=${current_price:.2f}, PnL=${pnl:.2f}")

        if dry_run:
            log("DRY RUN: Would submit exit order")
            return True, pnl

        # Submit market order to close
        order_request = MarketOrderRequest(
            symbol='SPY',
            qty=qty,
            side=OrderSide.SELL,
            time_in_force=TimeInForce.DAY
        )

        order = trading_client.submit_order(order_request)
        log(f"Exit order submitted: ID={order.id}, STATUS={order.status}")

        # Update state
        state['daily_pnl'] += pnl
        state['position'] = {}  # Clear position

        log(f"Position closed: PnL=${pnl:.2f}, Daily PnL=${state['daily_pnl']:.2f}")
        return True, pnl

    except Exception as e:
        log(f"ERROR submitting exit order: {e}")
        return False, 0.0


def check_exits(trading_client, state, dry_run=False):
    """Check if position should be exited (stop-first priority)"""
    position = state.get('position', {})

    if not position or not position.get('qty'):
        log("No open position to monitor")
        return False

    stop_price = position.get('stop_price')
    target_price = position.get('target_price')

    if not stop_price or not target_price:
        log("ERROR: Position missing stop/target prices")
        return False

    log(f"Position: QTY={position['qty']}, ENTRY=${position['entry_price']:.2f}, STOP=${stop_price:.2f}, TARGET=${target_price:.2f}")

    # Get current price
    current_price = get_current_price(trading_client)

    if current_price is None:
        log("ERROR: Unable to get current price")
        return False

    # Stop-first priority
    if current_price <= stop_price:
        log(f"STOP HIT: ${current_price:.2f} <= ${stop_price:.2f}")
        success, pnl = submit_exit_order(
            trading_client,
            position,
            'STOP',
            current_price,
            state,
            dry_run=dry_run
        )
        return success

    elif current_price >= target_price:
        log(f"TARGET HIT: ${current_price:.2f} >= ${target_price:.2f}")
        success, pnl = submit_exit_order(
            trading_client,
            position,
            'TARGET',
            current_price,
            state,
            dry_run=dry_run
        )
        return success

    else:
        log(f"Position in-range: ${current_price:.2f} (stop=${stop_price:.2f}, target=${target_price:.2f})")
        return False


def main():
    """Main position monitor logic"""
    parser = argparse.ArgumentParser(description='SPY ORB Position Monitor')
    parser.add_argument('--once', action='store_true', help='Run once and exit (for cron)')
    parser.add_argument('--dry-run', action='store_true', help='Dry run mode (no actual orders)')
    args = parser.parse_args()

    log("=" * 60)
    log("SPY ORB POSITION MONITOR START")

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
        if not clock.is_open:
            log("Market is CLOSED")
            return 0

        log(f"Market is OPEN (closes at {clock.next_close})")

        # Load state
        state = load_state()

        if state is None:
            log("No state file found")
            return 0

        # Check for exits
        exit_executed = check_exits(trading_client, state, dry_run=args.dry_run)

        if exit_executed:
            # Save updated state
            save_state(state)
            log("Exit executed successfully")
        else:
            log("No exit conditions met")

        log("SPY ORB POSITION MONITOR COMPLETE")
        return 0

    except Exception as e:
        log(f"FATAL ERROR: {e}")
        import traceback
        log(traceback.format_exc())
        return 1


if __name__ == '__main__':
    sys.exit(main())

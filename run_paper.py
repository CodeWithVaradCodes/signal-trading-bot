"""Convenience launcher: paper trading with real live prices.

Usage:
    python run_paper.py                      # file feed source, pasted signals
    python run_paper.py --source mock        # demo signals
    python run_paper.py --source x           # X.com signals (needs X_BEARER_TOKEN)
    python run_paper.py --source all --once  # every source, one cycle
"""

from bot.main import main

if __name__ == "__main__":
    main()

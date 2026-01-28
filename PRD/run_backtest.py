"""Wrapper script to run backtest with proper encoding."""
import sys
import os
import io

# Set environment variables for UTF-8
os.environ['PYTHONIOENCODING'] = 'utf-8'
os.environ['PYTHONUTF8'] = '1'

# Force UTF-8 output with error handling
try:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
except:
    pass

# Suppress the smartmoneyconcepts print statement by patching before import
import builtins
_original_print = builtins.print
def _patched_print(*args, **kwargs):
    try:
        msg = ' '.join(str(a) for a in args)
        if 'SmartMoneyConcepts' in msg or 'star' in msg.lower():
            return  # Skip the GitHub star message
        return _original_print(*args, **kwargs)
    except UnicodeEncodeError:
        # Fallback for encoding issues
        safe_msg = msg.encode('ascii', errors='replace').decode('ascii')
        return _original_print(safe_msg, **kwargs)
builtins.print = _patched_print

if __name__ == "__main__":
    # Now import and run the backtest
    from backtest_idm_comparison import main
    results = main()

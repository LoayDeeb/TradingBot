import asyncio
import os
from dotenv import load_dotenv
load_dotenv()
from telegram_bot import TelegramBot
from database import get_signal_history
from chart_generator import generate_chart
from data_fetcher import fetch_ohlc

signals = get_signal_history('US100_Spot', limit=1)
if not signals:
    print('No signals found')
    exit(1)

signal = signals[0]
print(f'Signal: {signal.signal_type} {signal.symbol}')

# Generate fresh chart with the fix (no SMC overlays for simplicity)
print('Fetching OHLC data...')
ohlc = fetch_ohlc('US100_Spot', 'M15', 500)
print(f'OHLC rows: {len(ohlc)}')

print('Generating chart...')
chart_path = generate_chart(ohlc, signal)
print(f'Chart generated: {chart_path}')

# Check dimensions
from PIL import Image
img = Image.open(chart_path)
print(f'Chart dimensions: {img.size}')

bot = TelegramBot()
chat_id = 1928289745
print(f'Sending to chat_id: {chat_id}')

async def send():
    try:
        await bot.application.initialize()
        await bot.send_signal(chat_id, signal, chart_path)
        print('Signal sent successfully!')
    except Exception as e:
        print(f'Error: {type(e).__name__}: {e}')

asyncio.run(send())

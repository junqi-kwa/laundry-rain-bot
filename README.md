# 🌧 Laundry Rain Reminder Bot

A Telegram bot that alerts your family group when rain is forecasted within 60 minutes for a specific location in Singapore. Built to prevent laundry from getting wet.

## Features

- 🎯 Hyperlocal forecast using Tomorrow.io (minutely precision)
- 🔕 Smart alert — one alert per rain session, no spam
- ⏰ Daytime only (8am–5pm SGT)
- 🔄 Re-arms 30 min after rain clears
- 🇨🇳 Chinese alerts for family readability
- 📱 Posts to Telegram group

## Rain Classifications

| Level | Intensity | Message |
|-------|-----------|---------|
| 🌦 Light | 0.1–2.5 mm/h | 小雨，收衣服吧～ |
| 🌧 Moderate | 2.5–10 mm/h | 要下雨了，快收衣服！ |
| ⛈ Heavy | 10–30 mm/h | 大雨！赶紧收衣服！ |
| 🌩 Thunderstorm | > 30 mm/h | 雷阵雨！快收快收！ |

## Alert Logic

```
ARMED → rain detected → fire alert → ALERTED
ALERTED → rain stops → CLEARING (30-min timer starts)
CLEARING → 30 min passes with no rain → ARMED (ready again)
CLEARING → rain returns → ALERTED (no new alert)
```

## Setup

### 1. Clone the repo
```bash
git clone https://github.com/yourusername/laundry-rain-bot
cd laundry-rain-bot
```

### 2. Install dependencies
```bash
pip install "python-telegram-bot==21.*" httpx apscheduler python-dotenv
```

### 3. Create your .env file
```bash
cp .env.example .env
nano .env  # fill in your values
```

### 4. Configure your location
In `bot.py`, update the coordinates to your location:
```python
LAT = 1.XXXX   # your latitude
LON = 103.XXXX  # your longitude
```

### 5. Run manually to test
```bash
python3 bot.py
```

### 6. Run as a systemd service (Linux/Raspberry Pi)
```bash
sudo cp rain-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable rain-bot
sudo systemctl start rain-bot
```

## Configuration

All settings are at the top of `bot.py`:

| Variable | Default | Description |
|----------|---------|-------------|
| `POLL_INTERVAL_SEC` | 600 | Poll every 10 min (144 calls/day, within Tomorrow.io free tier) |
| `RAIN_LOOKAHEAD_MIN` | 60 | Check for rain within next 60 min |
| `ALERT_START_HOUR` | 8 | Start alerts at 8am SGT |
| `ALERT_END_HOUR` | 17 | Stop alerts at 5pm SGT |
| `REARM_CLEAR_MIN` | 30 | Re-arm after 30 min of clear sky |

## API Usage

Tomorrow.io free tier: 500 calls/day, 25/hour
This bot uses 144 calls/day at default settings — well within limits.

## Requirements

- Raspberry Pi (or any always-on Linux machine)
- [Tomorrow.io](https://tomorrow.io) free account
- Telegram bot token (via [@BotFather](https://t.me/botfather))
- Telegram group with bot as admin

## Useful Commands

```bash
# Check status
sudo systemctl status rain-bot

# View live logs
journalctl -u rain-bot -f

# Restart after changes
sudo systemctl restart rain-bot

# Stop
sudo systemctl stop rain-bot
```

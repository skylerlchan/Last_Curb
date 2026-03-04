# Quick Start - Last Curb Web App

Get the parking finder web app running in 5 minutes!

## Prerequisites Check

```bash
# Check Python version (need 3.8+)
python --version

# Check Node.js version (need 16+)
node --version

# Check npm is installed
npm --version
```

If any command fails, install the missing software first.

## Step 1: Install Backend Dependencies (2 min)

```bash
cd src/api
pip install -r requirements.txt
```

## Step 2: Start Backend API (30 sec)

```bash
# From src/api directory
python app.py
```

**Expected output:**
```
============================================================
Last Curb API Server Starting
============================================================
REST API: http://localhost:5000
```

Leave this terminal running!

## Step 3: Install Frontend Dependencies (3 min)

Open a **NEW terminal**:

```bash
cd webapp
npm install
```

## Step 4: Configure Mapbox Token (1 min)

1. Go to [https://account.mapbox.com/](https://account.mapbox.com/)
2. Sign up (free)
3. Copy your default public token (starts with `pk.`)
4. Create `.env` file:

```bash
# In webapp/ directory
cp .env.example .env
```

5. Edit `webapp/.env` and paste your token:

```env
REACT_APP_MAPBOX_TOKEN=pk.YOUR_TOKEN_HERE
REACT_APP_API_URL=http://localhost:5000
```

## Step 5: Start Frontend (30 sec)

```bash
# From webapp/ directory
npm start
```

Browser opens automatically to [http://localhost:3000](http://localhost:3000)

## Step 6: Test It Out!

1. **Grant location permission** when prompted
2. **See your location** as blue pulsing dot
3. **Click parking markers** to view spot details
4. **Tap "View Camera"** to see live feed
5. **Tap "Navigate"** to get directions

## That's It!

You now have a working parking finder web app!

---

## If You See No Parking Spots

This is normal if you haven't run discovery yet.

**Option A: Use Test Data (Quick)**
```bash
# In a third terminal
cd src
python main.py --mode discover --days 0.1 --min-samples 5
```

**Option B: Run Full System**
```bash
# Collect data for 2 hours
cd src
python main.py --mode learn --interval 60 --rounds 120

# Then discover spots
python main.py --mode discover --days 0.1

# Then start monitoring
python main.py --mode monitor
```

---

## Daily Usage

**Start backend:**
```bash
cd src/api && python app.py
```

**Start frontend:**
```bash
cd webapp && npm start
```

**That's it!**

---

## Troubleshooting

**Map is gray/not loading**
- Check Mapbox token in `.env`
- Refresh page (Ctrl+R or Cmd+R)

**No connection / orange badge**
- Check Flask backend is running
- Visit http://localhost:5000/health

**No parking spots**
- Run discovery: `python src/main.py --mode discover`
- Check API: `curl http://localhost:5000/api/spots`

---

## Full Documentation

See [WEBAPP_SETUP.md](WEBAPP_SETUP.md) for complete guide

---

**Enjoy your new parking finder app!** 🚗🅿️

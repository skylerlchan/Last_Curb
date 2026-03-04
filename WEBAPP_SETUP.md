# Last Curb Web App - Complete Setup Guide

This guide will help you get the Last Curb web application running on your machine.

## Architecture

```
┌─────────────────────────────────────────────┐
│  React Frontend (http://localhost:3000)     │
│  - Mapbox map interface                     │
│  - Real-time spot updates                   │
│  - User location tracking                   │
└────────────────┬────────────────────────────┘
                 │ HTTP + WebSocket
                 ↓
┌─────────────────────────────────────────────┐
│  Flask API (http://localhost:5000)          │
│  - REST endpoints                           │
│  - Socket.IO server                         │
│  - Database queries                         │
│  - Camera image proxy                       │
└────────────────┬────────────────────────────┘
                 │
                 ↓
┌─────────────────────────────────────────────┐
│  Existing Last Curb System                  │
│  - SQLite database (lastcurb.db)           │
│  - Monitoring daemon                        │
│  - Spot discovery                           │
└─────────────────────────────────────────────┘
```

## Prerequisites

**Software:**
- Python 3.8+ (for Flask backend)
- Node.js 16+ and npm (for React frontend)
- Mapbox account (free tier)

**Last Curb System:**
- Database with discovered parking spots
- Monitoring system running (optional, but recommended)

## Step 1: Install Backend API Dependencies

```bash
cd src/api
pip install -r requirements.txt
```

This installs:
- Flask (web framework)
- Flask-CORS (cross-origin requests)
- Flask-SocketIO (WebSocket support)
- Pillow (image processing)
- watchdog (file monitoring)

## Step 2: Test Backend API

Start the Flask server:

```bash
cd src/api
python app.py
```

You should see:
```
============================================================
Last Curb API Server Starting
============================================================
REST API: http://localhost:5000
WebSocket: ws://localhost:5000
Watching: c:\...\output\spot_status.json
============================================================
```

**Test endpoints:**

Open a new terminal and test:

```bash
# Get all spots
curl http://localhost:5000/api/spots

# Get system stats
curl http://localhost:5000/api/stats

# Health check
curl http://localhost:5000/health
```

If you get JSON responses, the backend is working!

## Step 3: Install Frontend Dependencies

Open a new terminal (keep Flask running):

```bash
cd webapp
npm install
```

This may take a few minutes. It installs:
- React and ReactDOM
- Mapbox GL JS and react-map-gl
- Socket.IO client
- Tailwind CSS
- Framer Motion (animations)

## Step 4: Configure Environment Variables

Create `.env` file:

```bash
cd webapp
cp .env.example .env
```

Edit `webapp/.env` and add your Mapbox token:

```env
REACT_APP_MAPBOX_TOKEN=pk.YOUR_MAPBOX_TOKEN_HERE
REACT_APP_API_URL=http://localhost:5000
```

**Get a Mapbox token:**
1. Go to [https://account.mapbox.com/](https://account.mapbox.com/)
2. Sign up (free, no credit card required)
3. Go to "Access tokens" page
4. Click "Create a token" (or use default public token)
5. Copy the token starting with `pk.`
6. Paste into `.env` file

## Step 5: Start React Development Server

```bash
cd webapp
npm start
```

The app will automatically open in your browser at [http://localhost:3000](http://localhost:3000)

## Step 6: Grant Location Permission

When the app loads, your browser will prompt for location access. Click "Allow" to see your position on the map.

## Testing the Complete System

### Verify Everything is Working:

1. **Backend Running**: Terminal shows "Last Curb API Server Starting"
2. **Frontend Running**: Browser opens to localhost:3000
3. **WebSocket Connected**: Green "Live Updates" badge at top of screen
4. **Map Loads**: Mapbox map displays with NYC centered
5. **User Location**: Blue pulsing dot shows your location
6. **Parking Spots**: Colored markers show parking spots (if any discovered)

### If You See No Parking Spots:

This is normal if you haven't run spot discovery yet. To get spots:

```bash
# In a third terminal, run discovery
cd src
python main.py --mode discover --days 0.1 --min-samples 5
```

Wait a few minutes, then refresh the web app.

### Test Real-Time Updates:

If monitoring is running, you'll see spots update in real-time:

```bash
# Start monitoring (in another terminal)
cd src
python main.py --mode monitor
```

Watch the web app - when a spot state changes, it updates instantly!

### Test Camera Feeds:

1. Click any parking spot marker on the map
2. Bottom sheet slides up with spot details
3. Click "Tap to view live camera"
4. Modal opens showing camera feed with highlighted parking spot

## Common Issues

### Issue: Map not loading

**Symptoms**: Gray screen where map should be

**Solutions:**
- Check `.env` file has correct Mapbox token
- Verify token at [https://account.mapbox.com/](https://account.mapbox.com/)
- Check browser console (F12) for errors
- Try regenerating Mapbox token

### Issue: WebSocket not connecting

**Symptoms**: Orange "Connecting..." badge at top

**Solutions:**
- Verify Flask backend is running on port 5000
- Check no other app is using port 5000
- Try restarting both backend and frontend
- Check firewall isn't blocking localhost:5000

### Issue: No parking spots visible

**Symptoms**: Map loads but no markers appear

**Solutions:**
- Check database has spots: `sqlite3 data/lastcurb.db "SELECT COUNT(*) FROM spots WHERE is_active=1"`
- Test backend API: `curl http://localhost:5000/api/spots`
- Run spot discovery: `python src/main.py --mode discover`
- Check browser console for errors

### Issue: Camera feeds not loading

**Symptoms**: Modal opens but shows "Failed to load camera feed"

**Solutions:**
- Verify NYC camera API is accessible
- Check backend logs for errors
- Try accessing camera directly: `curl http://localhost:5000/api/cameras/{camera_id}/image`
- Camera may be offline (NYC's side)

### Issue: Location not working

**Symptoms**: No blue dot on map

**Solutions:**
- Grant location permission when prompted
- Check browser settings allow location
- HTTPS required in production (localhost is OK)
- Falls back to NYC center if denied

## Development Workflow

### Typical Development Session:

**Terminal 1 - Backend API:**
```bash
cd src/api
python app.py
```

**Terminal 2 - Frontend:**
```bash
cd webapp
npm start
```

**Terminal 3 - Monitoring (optional):**
```bash
cd src
python main.py --mode monitor
```

Leave all three running while developing!

### Making Changes:

**Backend (Flask):**
- Edit files in `src/api/`
- Restart Flask server (Ctrl+C, then `python app.py`)

**Frontend (React):**
- Edit files in `webapp/src/`
- Saves automatically hot-reload (no restart needed)

## Production Deployment

### Backend:

Deploy Flask API to:
- Heroku
- DigitalOcean App Platform
- AWS Elastic Beanstalk
- Any VPS with Python

### Frontend:

Build production version:
```bash
cd webapp
npm run build
```

Deploy `build/` folder to:
- **Vercel** (recommended, automatic)
- **Netlify** (drag & drop)
- **GitHub Pages**
- Any static hosting

Update `.env.production`:
```env
REACT_APP_MAPBOX_TOKEN=pk.YOUR_PRODUCTION_TOKEN
REACT_APP_API_URL=https://your-backend-url.com
```

## Next Steps

1. **Customize Styling**: Edit `webapp/tailwind.config.js` for colors
2. **Add Features**: Extend components in `webapp/src/components/`
3. **Improve Backend**: Add authentication, rate limiting, caching
4. **Mobile App**: Use React Native with same backend
5. **Analytics**: Track popular spots, user patterns

## Resources

- [Flask Documentation](https://flask.palletsprojects.com/)
- [React Documentation](https://react.dev/)
- [Mapbox GL JS API](https://docs.mapbox.com/mapbox-gl-js/api/)
- [Socket.IO Documentation](https://socket.io/docs/v4/)
- [Tailwind CSS](https://tailwindcss.com/docs)

## Support

For issues:
1. Check this guide's troubleshooting section
2. Review browser console (F12) for errors
3. Check Flask terminal for backend errors
4. Open GitHub issue with error logs

---

**You now have a fully functional, modern parking finder web app!**

Open [http://localhost:3000](http://localhost:3000) and start finding parking spots.

# Run MarketMind on another computer

Works on Windows, Mac and Linux. Free: no cloud, no domain, no API keys needed.

## On the computer that already has MarketMind

```bash
./pack.sh
```

This makes `MarketMind-copy.zip`: the code, market data, forecasts and the demo account. API keys and all other
accounts are left out. Move the zip with a USB stick or Google Drive.

## On the other computer

1. Install **Docker Desktop** from https://www.docker.com/products/docker-desktop and open it. Wait until it says it's running.
   You need about 10 GB of free disk and 8 GB of memory.
2. Unzip `MarketMind-copy.zip`.
3. Open a terminal **in the MarketMind folder** (Windows: right-click the folder, then "Open in Terminal") and run:

   ```bash
   docker compose up -d --build
   ```

   The first time takes 10-15 minutes, and needs the internet. Later starts take seconds.
4. Open http://localhost:3000 in Chrome or Edge. Sign in with the demo account, or create a new one.

Prices then update every hour by themselves while the computer is on.

## Admin access on that computer

The copy has no admin accounts (only the demo), so your own admin email and password say "Email or password is
incorrect" there. Make an admin on that computer instead, in the MarketMind folder:

```bash
docker compose exec api python -m app.admin create --email you@example.com --name "Your name" --super
```

It asks you to type a password (nothing shows while you type). `--super` means password only, no 6-digit code.
This account lives only on that computer.

## Optional: the Mind chat

Copy `backend/.env.example` to `backend/.env`, put your own free key after `GEMINI_API_KEY=`
(aistudio.google.com > Get API key), then run `docker compose up -d` again. Never share that file.

## If something goes wrong

- **"port is already allocated" for 5432:** that computer has its own PostgreSQL. Make a file called `.env` next to
  `docker-compose.yml` containing `DB_PORT=5433`, and run the command again.
- **"port is already allocated" for 3000:** close the other program that uses it, then run the command again.
- **Page doesn't open yet:** run `docker compose ps`. The first start waits while the data loads.
- **Stop it:** `docker compose stop`. **Never** use `docker compose down -v`: it deletes the data.

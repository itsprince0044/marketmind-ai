# Putting MarketMind online for a client

This runs the same Docker setup on a rented server and adds two things:
- a database password;
- HTTPS, handled by Caddy, which gets the certificate and renews it by itself.

The client gets a link such as `https://203.0.113.5.sslip.io` (your server's address, `.sslip.io`). They can use it any time, and your Mac can be off.

Files involved: `docker-compose.prod.yml` and `Caddyfile`. A full run of these steps was tested on the Mac.

## 1. Rent a server (you do this: it needs an account and payment)

- **Size:** Ubuntu 24.04 with **4 GB of memory**. MarketMind uses about 1.2 GB when idle, and the hourly job needs more. Hetzner, DigitalOcean and Vultr all have one at roughly €5–25 a month.
- **Sign-in:** add your Mac's SSH key when you create it. Your key is `~/.ssh/id_ed25519.pub`; make one with `ssh-keygen -t ed25519` if you don't have one.
- **Address:** note the server's IP address. Below it's `IP`.

**No domain needed:** `IP.sslip.io` points to your server for free. If you buy a domain later, point an A record at the IP and use that name instead.

## 2. Prepare the server (once)

```bash
ssh root@IP
curl -fsSL https://get.docker.com | sh
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw --force enable
mkdir -p /opt/marketmind && exit
```

## 3. Copy the project from your Mac

Run this in the project folder on your Mac. It sends the code, `backend/.env` (your API keys) and the SEC files. It leaves out your login file, other projects' files and build folders.

```bash
rsync -az --delete --include backend/.env --exclude .env --exclude node_modules --exclude .venv --exclude .next \
  --exclude .git --exclude .claude --exclude '__pycache__' --exclude '*.docx' --exclude '~$*' \
  --exclude ADMIN-TEST-LOGIN.txt ./ root@IP:/opt/marketmind/
```

- **What `--exclude .env` does:** it stops the copy from overwriting the server's own `.env` (step 4).
- **What `--include backend/.env` does:** it still sends your API keys. Keep it first; rsync uses the first rule that matches.

## 4. Server settings (once)

```bash
ssh root@IP
cd /opt/marketmind
printf 'DOMAIN=IP.sslip.io\nPOSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 24)" > .env   # put the real IP in DOMAIN
echo "alias dc='docker compose -f docker-compose.yml -f docker-compose.prod.yml'" >> ~/.bashrc && . ~/.bashrc
dc up -d db
exit
```

## 5. Copy your data from the Mac (once)

This copies all prices, forecasts, track records, news and accounts, so the server doesn't spend days rebuilding history. Run it on the Mac (about 320 MB):

```bash
docker compose exec -T db pg_dump -U prince --no-owner --clean --if-exists marketmind | ssh root@IP "cd /opt/marketmind && docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T db psql -q -U prince -d marketmind"
```

## 6. Start everything

```bash
ssh root@IP
cd /opt/marketmind && dc up -d --build
dc ps
```

- **The first build takes 5–10 minutes.**
- **Open `https://IP.sslip.io`.** The certificate arrives within a minute of the first visit.
- **Sign in with the demo account.**
- **From then on, the server's hourly job keeps its own data current.**

## 7. Send the client

- **The link:** `https://IP.sslip.io`.
- **The demo login:** email and password from `ADMIN-TEST-LOGIN.txt`. Send the password in a separate message from the link.
- **One line of context**, for example: "A working preview of MarketMind with real end-of-day data. It's for education and research, not investment advice. Predictions are shown with their real track record."

## Updating after you change the code

Re-run step 3, then:

```bash
ssh root@IP
cd /opt/marketmind && dc up -d --build
```

Don't repeat step 5. The server now has newer data than your Mac.

## Good to know

- **Sign-ups are open:** anyone with the link can create an account. Each account can ask Mind 40 questions a day, and they all share your Gemini free-tier limit.
- **Accounts and backups:** the server has copies of all your local accounts. There are no automatic backups yet; your server provider's snapshot option (about 20% extra) is the easy fix.
- **Data licence:** prices and news come from free sources that don't allow commercial use. That's fine for a private preview, but sort it out before charging anyone.
- **Never run `docker compose down -v` on the server either.** The `-v` deletes the database.

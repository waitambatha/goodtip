#!/bin/bash
# goodtip.com.au's nginx vhost: every http and www address goes to
# https://goodtip.com.au in ONE hop (Ian, 17 Dec 2026).
#
#   sudo bash install-live-vhost.sh
#
# Before (what certbot left): http://www... -> https://www... (hop 1), and
# https://www... then served the whole site as a second copy of it.
# After:
#   http://goodtip.com.au/x       -> 301 https://goodtip.com.au/x
#   http://www.goodtip.com.au/x   -> 301 https://goodtip.com.au/x
#   https://www.goodtip.com.au/x  -> 301 https://goodtip.com.au/x
#   https://goodtip.com.au/x      -> the site, exactly as before
#
# The site's own server block is unchanged: same upstream, same static alias,
# same headers, same certificate. Safe to re-run; keeps a backup; puts the old
# file back by itself if nginx refuses the new one.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo bash $0" >&2; exit 1; }

ENABLED=/etc/nginx/sites-enabled/goodtip
TARGET=$(readlink -f "$ENABLED")
CERT=/etc/letsencrypt/live/goodtip.com.au/fullchain.pem
STAMP=$(date +%Y%m%d-%H%M%S)
# Outside sites-enabled: nginx loads every file in there, and a backup copy
# would declare goodtip.com.au a second time.
BACKUP=/etc/nginx/goodtip.vhost.bak-$STAMP

[ -f "$TARGET" ] || { echo "ERROR: $ENABLED not found." >&2; exit 1; }

# 1. The certificate must cover www, or https://www.goodtip.com.au shows a
#    browser warning before the redirect can run.
if openssl x509 -in "$CERT" -noout -ext subjectAltName | grep -q "DNS:www.goodtip.com.au"; then
  echo "==> certificate already covers www.goodtip.com.au"
else
  echo "==> adding www.goodtip.com.au to the certificate"
  certbot certonly --nginx --cert-name goodtip.com.au \
    -d goodtip.com.au -d www.goodtip.com.au --expand --non-interactive
fi

# 2. The new vhost.
cp -a "$TARGET" "$BACKUP"
echo "==> backup of the current vhost: $BACKUP"
cat > "$TARGET" <<'NGINX'
# goodtip.com.au -- installed by deploy/install-live-vhost.sh (in the repo).
# One address for the site: https://goodtip.com.au. Everything else is a
# single 301 to it, path and query kept.

upstream goodtipservice {
    server 127.0.0.1:8000 fail_timeout=0;
}

# http, either host -> https://goodtip.com.au
server {
    listen 80;
    server_name goodtip.com.au www.goodtip.com.au;
    return 301 https://goodtip.com.au$request_uri;
}

# https://www -> https://goodtip.com.au
server {
    listen 443 ssl http2;
    server_name www.goodtip.com.au;
    ssl_certificate /etc/letsencrypt/live/goodtip.com.au/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/goodtip.com.au/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    return 301 https://goodtip.com.au$request_uri;
}

# The site.
server {
    listen 443 ssl http2;
    server_name goodtip.com.au;
    client_max_body_size 10M;
    ssl_certificate /etc/letsencrypt/live/goodtip.com.au/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/goodtip.com.au/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;

    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header Cross-Origin-Opener-Policy "same-origin" always;

    location /static/ {
        alias /home/mbatha-goodtip/projects/goodtip/staticfiles/;
        expires 30d;
        add_header Cache-Control "public, immutable";
    }

    location / {
        proxy_pass http://goodtipservice;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_redirect off;
    }
}
NGINX

# 3. Check, then reload; on any refusal, put the old file back.
if ! nginx -t; then
  echo "nginx refused the new vhost; restoring the old one." >&2
  cp -a "$BACKUP" "$TARGET"
  nginx -t && systemctl reload nginx
  exit 1
fi
systemctl reload nginx
echo "==> nginx reloaded"

# 4. Show what each address does now.
sleep 1
for u in http://goodtip.com.au/about/ http://www.goodtip.com.au/about/ "https://www.goodtip.com.au/about/?x=1" https://goodtip.com.au/about/; do
  printf '%-42s ' "$u"
  curl -s -o /dev/null -m 15 -w '%{http_code} %{redirect_url}\n' "$u" || echo "(no answer)"
done
echo
echo "Expected: three 301s to https://goodtip.com.au/..., and the last one not a 301."
echo "To undo: sudo cp $BACKUP $TARGET && sudo nginx -t && sudo systemctl reload nginx"

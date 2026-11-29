#!/usr/bin/env zsh
set -e

# ============================================================
# SHOPLEX — ALL DASHBOARD LOGIN CREDENTIALS (DEMO ACCOUNTS)
# ============================================================
# 1. Owner Dashboard (http://localhost:3004/login)
#    Email   : owner@shoplex.local
#    Password: Shoplex-Demo-2026!
#
# 2. Admin Dashboard (http://localhost:3002/login)
#    Email   : admin@shoplex.local
#    Password: Shoplex-Demo-2026!
#
# 3. Manager Dashboard (http://localhost:3003/login)
#    Email   : manager@shoplex.local
#    Password: Shoplex-Demo-2026!
#
# 4. Seller Dashboard (http://localhost:3001/login)
#    Email   : seller@shoplex.local
#    Password: Shoplex-Demo-2026!
#
# 5. Customer Storefront (http://localhost:3000/login)
#    Email   : customer@shoplex.local
#    Password: Shoplex-Demo-2026!
# ============================================================

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT_DIR"

cleanup() {
  echo "\nStopping all SHOPLEX servers..."
  kill $(jobs -p) 2>/dev/null || true
  exit 0
}
trap cleanup INT TERM

echo "============================================================"
echo "  SHOPLEX — Starting Backend API + All 5 Frontend Portals"
echo "============================================================"
echo "  Backend API   : http://localhost:8000/api/docs/"
echo "------------------------------------------------------------"
echo "  1. Owner Portal    : http://localhost:3004/login"
echo "     Email           : owner@shoplex.local"
echo "     Password        : Shoplex-Demo-2026!"
echo ""
echo "  2. Admin Portal    : http://localhost:3002/login"
echo "     Email           : admin@shoplex.local"
echo "     Password        : Shoplex-Demo-2026!"
echo ""
echo "  3. Manager Portal  : http://localhost:3003/login"
echo "     Email           : manager@shoplex.local"
echo "     Password        : Shoplex-Demo-2026!"
echo ""
echo "  4. Seller Portal   : http://localhost:3001/login"
echo "     Email           : seller@shoplex.local"
echo "     Password        : Shoplex-Demo-2026!"
echo ""
echo "  5. Customer Site   : http://localhost:3000/login"
echo "     Email           : customer@shoplex.local"
echo "     Password        : Shoplex-Demo-2026!"
echo "============================================================"
echo "Press Ctrl + C to stop all servers.\n"

export DJANGO_CORS_ALLOWED_ORIGINS="http://localhost:3000,http://localhost:3001,http://localhost:3002,http://localhost:3003,http://localhost:3004,http://127.0.0.1:3000,http://127.0.0.1:3001,http://127.0.0.1:3002,http://127.0.0.1:3003,http://127.0.0.1:3004"

"$ROOT_DIR/.venv/bin/python" "$ROOT_DIR/backend/manage.py" migrate --noinput
"$ROOT_DIR/.venv/bin/python" "$ROOT_DIR/backend/manage.py" seed_demo

"$ROOT_DIR/.venv/bin/python" "$ROOT_DIR/backend/manage.py" runserver 0.0.0.0:8000 &
(cd "$ROOT_DIR/frontend" && npm run dev --workspace=@shoplex/customer -- --webpack) &
(cd "$ROOT_DIR/frontend" && npm run dev --workspace=@shoplex/seller -- --webpack) &
(cd "$ROOT_DIR/frontend" && npm run dev --workspace=@shoplex/admin -- --webpack) &
(cd "$ROOT_DIR/frontend" && npm run dev --workspace=@shoplex/manager -- --webpack) &
(cd "$ROOT_DIR/frontend" && npm run dev --workspace=@shoplex/owner -- --webpack) &

wait

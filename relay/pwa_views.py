import json
import sqlite3
import uuid
from datetime import date
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import RelayDevice, RelayOperation, RelayTenant
from .views import _auth_client, _client_ip, _json_body

_PH = PasswordHasher()


def _open_tenant_db_ro(tenant: RelayTenant):
    if not tenant.snapshot_filename:
        return None
    snap_path: Path = settings.RELAY_SNAPSHOT_DIR / tenant.snapshot_filename
    if not snap_path.exists():
        return None
    conn = sqlite3.connect(f"file:{snap_path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def _f(val) -> float:
    try:
        return float(val or 0)
    except Exception:
        return 0.0


@require_GET
def pwa_index_view(request):
    return render(request, "relay/pwa.html")


@require_GET
def pwa_manifest_view(request):
    manifest = {
        "name": "SKYWOLF HORECA",
        "short_name": "HORECA",
        "description": "SKYWOLF HORECA — Restoran, KDS & Paket Servis Bulut Erişim",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait-primary",
        "background_color": "#0f172a",
        "theme_color": "#0f172a",
        "lang": "tr",
        "icons": [
            {"src": "/static/relay/horeca-logo.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
            {"src": "/static/relay/apple-touch-icon.png", "sizes": "512x512", "type": "image/png"},
        ],
    }
    return HttpResponse(json.dumps(manifest, ensure_ascii=False), content_type="application/manifest+json")


@require_GET
def pwa_sw_view(request):
    js = """
const CACHE_NAME = 'skywolf-horeca-pwa-v1';
const SHELL = ['/', '/manifest.webmanifest', '/static/relay/horeca-logo.png', '/static/relay/apple-touch-icon.png'];
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE_NAME).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET' || e.request.url.includes('/api/')) return;
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request).then((r) => r || caches.match('/'))));
});
""".strip()
    resp = HttpResponse(js, content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/"
    return resp


@csrf_exempt
@require_POST
def pwa_login_view(request):
    ip = _client_ip(request)
    rl_key = f"pwa_login_fail:{ip}"
    fails = int(cache.get(rl_key, 0) or 0)
    if fails >= 10:
        return JsonResponse({"ok": False, "error": "Çok fazla hatalı deneme. Lütfen 10 dakika sonra tekrar deneyin."}, status=429)

    body = _json_body(request)
    business_code = str(body.get("business_code", "")).strip().upper()
    pin = str(body.get("pin", "")).strip()
    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))
    device_id = str(body.get("device_id", "")).strip()[:128] or f"pwa-{uuid.uuid4().hex[:16]}"
    device_name = str(body.get("device_name", "iPhone / Web")).strip()[:128] or "iPhone / Web"

    tenant = RelayTenant.objects.filter(business_code=business_code, is_active=True).first()
    if not tenant or tenant.pin_code != pin:
        cache.set(rl_key, fails + 1, timeout=600)
        return JsonResponse({"ok": False, "error": "İşletme Kimlik No veya PIN kodu hatalı."}, status=401)

    conn = _open_tenant_db_ro(tenant)
    if conn is None:
        return JsonResponse(
            {"ok": False, "error": "Ana bilgisayar henüz ilk verisini buluta göndermemiş. Ana PC'de Bulut Relay'in açık olduğundan emin olun."},
            status=503,
        )

    try:
        user_row = conn.execute(
            "SELECT id, company_id, username, password_hash, full_name, role, is_active FROM users WHERE lower(username) = lower(?) LIMIT 1",
            (username,),
        ).fetchone()
        if not user_row or not user_row["is_active"]:
            cache.set(rl_key, fails + 1, timeout=600)
            return JsonResponse({"ok": False, "error": "Kullanıcı adı veya şifre hatalı."}, status=401)

        try:
            _PH.verify(user_row["password_hash"], password)
        except (VerifyMismatchError, Exception):
            cache.set(rl_key, fails + 1, timeout=600)
            return JsonResponse({"ok": False, "error": "Kullanıcı adı veya şifre hatalı."}, status=401)

        comp_row = conn.execute("SELECT id, name FROM companies WHERE id = ? LIMIT 1", (user_row["company_id"],)).fetchone()
        comp_name = comp_row["name"] if comp_row else tenant.company_name
    finally:
        conn.close()

    cache.delete(rl_key)
    device, created = RelayDevice.objects.get_or_create(
        tenant=tenant,
        device_id=device_id,
        defaults={"device_name": device_name, "revoked": False},
    )
    if not created:
        device.device_name = device_name
        device.revoked = False
        device.save(update_fields=["device_name", "revoked", "last_seen"])

    queued_count = tenant.operations.filter(status=RelayOperation.STATUS_QUEUED).count()
    return JsonResponse(
        {
            "ok": True,
            "token": device.client_token,
            "business_code": tenant.business_code,
            "company_name": comp_name,
            "host_online": tenant.is_host_online,
            "db_revision": tenant.db_revision,
            "queued_count": queued_count,
            "user": {
                "id": user_row["id"],
                "company_id": user_row["company_id"],
                "username": user_row["username"],
                "full_name": user_row["full_name"],
                "role": user_row["role"],
            },
        }
    )


@require_GET
def pwa_overview_view(request):
    device = _auth_client(request)
    if not device:
        return JsonResponse({"ok": False, "error": "Oturum geçersiz. Lütfen tekrar giriş yapın."}, status=401)
    tenant = device.tenant
    conn = _open_tenant_db_ro(tenant)
    if conn is None:
        return JsonResponse({"ok": False, "error": "Veritabanı anlık görüntüsü bulunamadı."}, status=404)

    try:
        cid = int(request.GET.get("company_id") or 1)
        cash_total = _f(conn.execute("SELECT COALESCE(SUM(CAST(balance AS REAL)),0) FROM cash_registers WHERE company_id=?", (cid,)).fetchone()[0])
        bank_total = _f(conn.execute("SELECT COALESCE(SUM(CAST(balance AS REAL)),0) FROM bank_accounts WHERE company_id=?", (cid,)).fetchone()[0])
        month_prefix = date.today().strftime("%Y-%m")
        monthly_sales = _f(
            conn.execute(
                "SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM invoices WHERE company_id=? AND status!='IPTAL' AND invoice_type='SATIS' AND invoice_date LIKE ?",
                (cid, f"{month_prefix}%"),
            ).fetchone()[0]
        )
        open_receivables = _f(
            conn.execute(
                "SELECT COALESCE(SUM(bal),0) FROM (SELECT SUM(CAST(debit AS REAL)-CAST(credit AS REAL)) AS bal FROM customer_movements WHERE company_id=? GROUP BY customer_id HAVING bal > 0)",
                (cid,),
            ).fetchone()[0]
        )
        crit_rows = conn.execute(
            """
            SELECT s.id, s.code, s.name, s.unit, CAST(s.min_stock AS REAL) AS min_stock,
                   COALESCE((SELECT SUM(sm.direction * CAST(sm.quantity AS REAL)) FROM stock_movements sm WHERE sm.stock_id=s.id AND sm.company_id=s.company_id), 0) AS qty
            FROM stocks s
            WHERE s.company_id=? AND s.is_active=1 AND CAST(s.min_stock AS REAL) > 0
            ORDER BY qty ASC
            """,
            (cid,),
        ).fetchall()
        critical_stocks = [
            {"id": r["id"], "code": r["code"], "name": r["name"], "unit": r["unit"], "qty": round(_f(r["qty"]), 2), "min_stock": round(_f(r["min_stock"]), 2)}
            for r in crit_rows
            if _f(r["qty"]) <= _f(r["min_stock"])
        ][:12]

        inv_rows = conn.execute(
            """
            SELECT i.id, i.invoice_no, i.invoice_type, i.status, i.invoice_date, CAST(i.grand_total AS REAL) AS grand_total,
                   COALESCE(c.title, '-') AS customer_name
            FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id
            WHERE i.company_id=? ORDER BY i.id DESC LIMIT 8
            """,
            (cid,),
        ).fetchall()
        recent_invoices = [dict(r) for r in inv_rows]
    finally:
        conn.close()

    queued_count = tenant.operations.filter(status=RelayOperation.STATUS_QUEUED).count()
    return JsonResponse(
        {
            "ok": True,
            "host_online": tenant.is_host_online,
            "db_revision": tenant.db_revision,
            "queued_count": queued_count,
            "snapshot_updated_at": tenant.snapshot_updated_at.isoformat() if tenant.snapshot_updated_at else None,
            "kpis": {
                "total_cash": round(cash_total, 2),
                "total_bank": round(bank_total, 2),
                "total_liquid": round(cash_total + bank_total, 2),
                "monthly_sales": round(monthly_sales, 2),
                "open_receivables": round(open_receivables, 2),
                "critical_stock_count": len(critical_stocks),
            },
            "critical_stocks": critical_stocks,
            "recent_invoices": recent_invoices,
        }
    )


@require_GET
def pwa_stocks_view(request):
    device = _auth_client(request)
    if not device:
        return JsonResponse({"ok": False, "error": "Oturum geçersiz."}, status=401)
    conn = _open_tenant_db_ro(device.tenant)
    if conn is None:
        return JsonResponse({"ok": False, "error": "Veri yok."}, status=404)
    try:
        cid = int(request.GET.get("company_id") or 1)
        q = (request.GET.get("q") or "").strip().lower()
        rows = conn.execute(
            """
            SELECT s.id, s.code, s.barcode, s.name, s.category, s.unit,
                   CAST(s.purchase_price AS REAL) AS purchase_price,
                   CAST(s.sale_price AS REAL) AS sale_price,
                   CAST(s.min_stock AS REAL) AS min_stock,
                   s.shelf_location,
                   COALESCE((SELECT SUM(sm.direction * CAST(sm.quantity AS REAL)) FROM stock_movements sm WHERE sm.stock_id=s.id AND sm.company_id=s.company_id), 0) AS qty
            FROM stocks s WHERE s.company_id=? AND s.is_active=1 ORDER BY s.name ASC
            """,
            (cid,),
        ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            if q and q not in f"{d['code']} {d['barcode']} {d['name']} {d['category']}".lower():
                continue
            d["qty"] = round(_f(d["qty"]), 2)
            items.append(d)
    finally:
        conn.close()
    return JsonResponse({"ok": True, "items": items[:250]})


@require_GET
def pwa_customers_view(request):
    device = _auth_client(request)
    if not device:
        return JsonResponse({"ok": False, "error": "Oturum geçersiz."}, status=401)
    conn = _open_tenant_db_ro(device.tenant)
    if conn is None:
        return JsonResponse({"ok": False, "error": "Veri yok."}, status=404)
    try:
        cid = int(request.GET.get("company_id") or 1)
        q = (request.GET.get("q") or "").strip().lower()
        rows = conn.execute(
            """
            SELECT c.id, c.code, c.title, c.account_type, c.phone, c.email, c.city, c.tax_no,
                   COALESCE((SELECT SUM(CAST(m.debit AS REAL) - CAST(m.credit AS REAL)) FROM customer_movements m WHERE m.customer_id=c.id AND m.company_id=c.company_id), 0) AS balance
            FROM customers c WHERE c.company_id=? ORDER BY c.title ASC
            """,
            (cid,),
        ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            if q and q not in f"{d['code']} {d['title']} {d['phone']} {d['city']}".lower():
                continue
            d["balance"] = round(_f(d["balance"]), 2)
            items.append(d)
    finally:
        conn.close()
    return JsonResponse({"ok": True, "items": items[:250]})


@require_GET
def pwa_finance_view(request):
    device = _auth_client(request)
    if not device:
        return JsonResponse({"ok": False, "error": "Oturum geçersiz."}, status=401)
    conn = _open_tenant_db_ro(device.tenant)
    if conn is None:
        return JsonResponse({"ok": False, "error": "Veri yok."}, status=404)
    try:
        cid = int(request.GET.get("company_id") or 1)
        registers = [
            dict(r)
            for r in conn.execute(
                "SELECT id, code, name, currency, CAST(balance AS REAL) AS balance FROM cash_registers WHERE company_id=? ORDER BY id ASC",
                (cid,),
            ).fetchall()
        ]
        banks = [
            dict(r)
            for r in conn.execute(
                "SELECT id, code, bank_name, currency, CAST(balance AS REAL) AS balance FROM bank_accounts WHERE company_id=? ORDER BY id ASC",
                (cid,),
            ).fetchall()
        ]
        movements = [
            dict(r)
            for r in conn.execute(
                """
                SELECT m.id, m.cash_register_id, r.name AS register_name, m.movement_date, m.movement_type,
                       CAST(m.incoming AS REAL) AS incoming, CAST(m.outgoing AS REAL) AS outgoing,
                       m.description, m.ref_no, m.created_by
                FROM cash_movements m LEFT JOIN cash_registers r ON r.id=m.cash_register_id
                WHERE m.company_id=? ORDER BY m.id DESC LIMIT 40
                """,
                (cid,),
            ).fetchall()
        ]
    finally:
        conn.close()
    return JsonResponse({"ok": True, "registers": registers, "banks": banks, "movements": movements})


@require_GET
def pwa_invoices_view(request):
    device = _auth_client(request)
    if not device:
        return JsonResponse({"ok": False, "error": "Oturum geçersiz."}, status=401)
    conn = _open_tenant_db_ro(device.tenant)
    if conn is None:
        return JsonResponse({"ok": False, "error": "Veri yok."}, status=404)
    try:
        cid = int(request.GET.get("company_id") or 1)
        q = (request.GET.get("q") or "").strip().lower()
        rows = conn.execute(
            """
            SELECT i.id, i.invoice_no, i.invoice_type, i.status, i.invoice_date, i.due_date, i.payment_type,
                   CAST(i.grand_total AS REAL) AS grand_total, COALESCE(c.title, '-') AS customer_name
            FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id
            WHERE i.company_id=? ORDER BY i.id DESC LIMIT 100
            """,
            (cid,),
        ).fetchall()
        items = [dict(r) for r in rows if not q or q in f"{r['invoice_no']} {r['customer_name']} {r['invoice_type']}".lower()]
    finally:
        conn.close()
    return JsonResponse({"ok": True, "items": items})


@csrf_exempt
@require_POST
def pwa_submit_op_view(request):
    device = _auth_client(request)
    if not device:
        return JsonResponse({"ok": False, "error": "Oturum geçersiz."}, status=401)

    body = _json_body(request)
    op_id = str(body.get("op_id") or uuid.uuid4()).strip()[:64]
    command = str(body.get("command", "")).strip()[:128]
    payload = body.get("payload") or {}
    user_name = str(body.get("user_name", "iPhone Web")).strip()[:128]
    if not command:
        return JsonResponse({"ok": False, "error": "Komut belirtilmedi."}, status=400)

    tenant = device.tenant
    existing = RelayOperation.objects.filter(tenant=tenant, op_id=op_id).first()
    if existing:
        return JsonResponse({"ok": True, "duplicate": True, "op_id": op_id, "status": existing.status, "host_online": tenant.is_host_online})

    payload_json = json.dumps(payload, ensure_ascii=False)
    try:
        op = RelayOperation.objects.create(
            tenant=tenant,
            op_id=op_id,
            device_id=device.device_id,
            user_name=user_name,
            command=command,
            payload_json=payload_json,
            status=RelayOperation.STATUS_QUEUED,
        )
    except IntegrityError:
        return JsonResponse({"ok": True, "duplicate": True, "op_id": op_id, "status": RelayOperation.STATUS_QUEUED})

    try:
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(
                f"relay_host_{tenant.id}",
                {
                    "type": "relay_new_op",
                    "operation": {
                        "id": op.id,
                        "op_id": op.op_id,
                        "device_id": op.device_id,
                        "user_name": op.user_name,
                        "command": op.command,
                        "payload_json": op.payload_json,
                        "created_at": op.created_at.isoformat(),
                    },
                },
            )
    except Exception:
        pass

    return JsonResponse(
        {
            "ok": True,
            "op_id": op.op_id,
            "status": op.status,
            "host_online": tenant.is_host_online,
            "message": (
                "İşlem Ana PC'ye gönderildi, birkaç saniye içinde ekrana yansıyacaktır."
                if tenant.is_host_online
                else "Ana PC çevrimdışı — işlem bulut kuyruğuna alındı, bağlantı gelince otomatik işlenecektir."
            ),
        }
    )

import json
import sqlite3
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .horeca_rpc import (
    HORECA_ORDER_MUTATION_COMMANDS,
    find_open_table_order_dto,
    handle_horeca_read_command,
    resolve_order_dto_after_mutation,
)
from .models import RelayDevice, RelayOperation, RelayTenant
from .views import _auth_client, _client_ip, _json_body, is_host_outdated

_PH = PasswordHasher()

ALL_MODULES = [
    "HORECA", "STOK", "DEPO", "CARI", "FATURA", "FINANS", "FINANSAL_TAKIP",
    "MUHASEBE", "RAPORLAMA", "URETIM", "BAKIM", "POS", "EBELGE",
    "QR_BARKOD", "KURUMSAL", "SABLON", "DEVIR", "SISTEM", "SATIS",
]

ALL_PERMISSIONS = [
    "HORECA.READ", "HORECA.WRITE", "HORECA.KDS", "HORECA.OWNER",
    "STOK.READ", "STOK.WRITE", "DEPO.READ", "DEPO.WRITE",
    "CARI.READ", "CARI.WRITE", "FATURA.READ", "FATURA.WRITE",
    "FINANS.READ", "FINANS.WRITE", "MUHASEBE.READ", "MUHASEBE.WRITE",
    "POS.READ", "POS.WRITE", "URETIM.READ", "URETIM.WRITE",
    "SISTEM.READ", "SISTEM.WRITE", "ADMIN",
]


def _f(v) -> float:
    try:
        return float(v or 0)
    except Exception:
        return 0.0


def _open_ro(tenant: RelayTenant):
    if not tenant.snapshot_filename:
        return None
    p: Path = settings.RELAY_SNAPSHOT_DIR / tenant.snapshot_filename
    if not p.exists():
        return None
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def _safe_scalar(conn, sql: str, params=(), default=0.0):
    try:
        row = conn.execute(sql, params).fetchone()
        return _f(row[0]) if row and row[0] is not None else default
    except Exception:
        return default


HOST_ONLY_COMMANDS = {
    "create_database_backup",
    "restore_database_backup",
    "restore_database_backup_bytes",
    "open_backup_folder",
    "import_csv_migration",
    "execute_fiscal_rollover",
    "save_network_config",
    "register_cloud_relay_host",
    "rotate_cloud_relay_pin",
    "check_skywolf_license",
    "clear_saved_license",
    "save_printer_profile",
}


def _safe_rows(conn, sql: str, params=()):
    try:
        cur = conn.execute(sql, params)
        cols = [d[0] for d in (cur.description or [])]
        out = []
        for row in cur.fetchall():
            item = {}
            for idx, col in enumerate(cols):
                item[col] = row[idx]
            out.append(item)
        return out
    except Exception:
        return []


def _license_dto(tenant: RelayTenant | None = None):
    app_code = getattr(settings, "SKYWOLF_APP_CODE", "skywolf-horeca")
    return {
        "valid": True,
        "code": "ACTIVE",
        "message": "Bulut Relay üzerinden aktif HORECA lisansı.",
        "license_key": "",
        "hwid": tenant.hwid if tenant else "WEB-PWA",
        "app_code": app_code,
        "api_base_url": settings.SKYWOLF_LICENSE_API_URL,
        "product_page_url": f"{settings.SKYWOLF_LICENSE_API_URL}/products/{app_code}/",
        "package_name": "SKYWOLF HORECA Bulut",
        "expires_at": None,
        "is_trial": False,
        "modular": False,
        "modules": ALL_MODULES,
        "max_users": 99,
        "offline": False,
        "last_checked_at": None,
        "ai_enabled": False,
        "horeca_enabled": True,
    }


def _session_user_from_row(conn, row, fallback_company: str):
    comp = conn.execute("SELECT id, name, license_package FROM companies WHERE id=? LIMIT 1", (row["company_id"],)).fetchone()
    comp_name = comp["name"] if comp else fallback_company
    pkg = comp["license_package"] if comp and comp["license_package"] else "ENTERPRISE"
    try:
        perms = json.loads(row["permissions_json"] or "[]")
    except Exception:
        perms = []
    if not perms or row["role"] in ("ADMIN", "YONETICI", "PATRON"):
        perms = ALL_PERMISSIONS
    try:
        pol = json.loads(row["policy_json"] or "{}")
    except Exception:
        pol = {}
    return {
        "user_id": row["id"],
        "company_id": row["company_id"],
        "company_name": comp_name,
        "username": row["username"],
        "full_name": row["full_name"] or row["username"],
        "role": row["role"] or "ADMIN",
        "permissions": perms,
        "policy": {
            "max_discount_percent": _f(pol.get("max_discount_percent", 100)),
            "max_transaction_amount": _f(pol.get("max_transaction_amount", 999999999)),
            "backdated_days": int(pol.get("backdated_days", 365)),
            "work_start_hour": int(pol.get("work_start_hour", 0)),
            "work_end_hour": int(pol.get("work_end_hour", 23)),
            "allowed_warehouses": pol.get("allowed_warehouses") or [],
        },
        "active_modules": ALL_MODULES,
        "license_package": pkg,
    }


def _queue_op(device: RelayDevice, op_id: str, command: str, args: dict, user_name: str):
    tenant = device.tenant
    existing = RelayOperation.objects.filter(tenant=tenant, op_id=op_id).first()
    if existing:
        return {"duplicate": True, "op_id": op_id, "status": existing.status, "host_online": tenant.is_host_online}
    payload_json = json.dumps(args or {}, ensure_ascii=False)
    queued_dup = RelayOperation.objects.filter(
        tenant=tenant,
        command=command,
        payload_json=payload_json,
        status=RelayOperation.STATUS_QUEUED,
    ).first()
    if queued_dup:
        return {
            "duplicate": True,
            "op_id": queued_dup.op_id,
            "status": queued_dup.status,
            "host_online": tenant.is_host_online,
            "message": "Bu işlem zaten bulut kuyruğunda bekliyor; Ana Cihaz açılınca otomatik işlenecektir.",
        }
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
        return {"duplicate": True, "op_id": op_id, "status": RelayOperation.STATUS_QUEUED}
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
    prev_rev = tenant.db_revision
    host_was_online = tenant.is_host_online
    if host_was_online:
        # Wait up to 3.5s for Ana PC to apply the op and upload the fresh snapshot
        # so the very first UI refresh immediately reflects the add/delete!
        deadline = time.monotonic() + 3.5
        while time.monotonic() < deadline:
            time.sleep(0.2)
            cur_op = RelayOperation.objects.filter(id=op.id).values("status", "result_message").first()
            cur_rev = RelayTenant.objects.filter(id=tenant.id).values_list("db_revision", flat=True).first() or 0
            if cur_op and cur_op["status"] == RelayOperation.STATUS_REJECTED:
                return {
                    "duplicate": False,
                    "op_id": op.op_id,
                    "status": "REJECTED",
                    "error": cur_op["result_message"] or "İşlem Ana Bilgisayar tarafından reddedildi.",
                    "host_online": True,
                }
            if cur_op and cur_op["status"] == RelayOperation.STATUS_APPLIED and cur_rev > prev_rev:
                return {
                    "duplicate": False,
                    "op_id": op.op_id,
                    "status": "APPLIED",
                    "db_revision": cur_rev,
                    "host_online": True,
                }
    return {"duplicate": False, "op_id": op.op_id, "status": op.status, "host_online": tenant.is_host_online}


@csrf_exempt
@require_POST
def pwa_rpc_view(request):
    body = _json_body(request)
    cmd = str(body.get("cmd", "")).strip()
    args = body.get("args") or {}
    op_id = str(body.get("op_id") or "").strip()
    cid = int(body.get("company_id") or 1)
    user_name = str(body.get("user_name") or "Web Kullanıcı").strip()

    # 1. Public login command (Business Code + PIN + ERP Username/Password)
    if cmd == "pwa_web_login":
        ip = _client_ip(request)
        rl_key = f"pwa_login_fail:{ip}"
        fails = int(cache.get(rl_key, 0) or 0)
        if fails >= 10:
            return JsonResponse({"ok": False, "error": "Çok fazla hatalı deneme. 10 dakika sonra tekrar deneyin."}, status=429)

        biz = str(args.get("business_code", "")).strip().upper()
        pin = str(args.get("pin", "")).strip()
        uname = str(args.get("username", "")).strip()
        pw = str(args.get("password", ""))
        dev_id = str(args.get("device_id", "")).strip()[:128] or f"pwa-{uuid.uuid4().hex[:14]}"
        dev_name = str(args.get("device_name", "iPhone / Web")).strip()[:128]

        tenant = RelayTenant.objects.filter(business_code=biz, is_active=True).first()
        if not tenant or tenant.pin_code != pin:
            cache.set(rl_key, fails + 1, timeout=600)
            return JsonResponse({"ok": False, "error": "İşletme Kimlik No veya PIN kodu hatalı."}, status=401)

        conn = _open_ro(tenant)
        if conn is None:
            return JsonResponse(
                {"ok": False, "error": "Ana bilgisayar henüz ilk verisini buluta göndermemiş. Ana PC'de Bulut Relay'i açın."},
                status=503,
            )
        try:
            row = conn.execute(
                "SELECT * FROM users WHERE lower(username)=lower(?) LIMIT 1",
                (uname,),
            ).fetchone()
            if not row or not row["is_active"]:
                cache.set(rl_key, fails + 1, timeout=600)
                return JsonResponse({"ok": False, "error": "Kullanıcı adı veya şifre hatalı."}, status=401)
            try:
                _PH.verify(row["password_hash"], pw)
            except (VerifyMismatchError, Exception):
                cache.set(rl_key, fails + 1, timeout=600)
                return JsonResponse({"ok": False, "error": "Kullanıcı adı veya şifre hatalı."}, status=401)
            sess_user = _session_user_from_row(conn, row, tenant.company_name)
        finally:
            conn.close()

        cache.delete(rl_key)
        device, created = RelayDevice.objects.get_or_create(
            tenant=tenant,
            device_id=dev_id,
            defaults={"device_name": dev_name, "revoked": False},
        )
        if not created:
            device.device_name = dev_name
            device.revoked = False
            device.save(update_fields=["device_name", "revoked", "last_seen"])
        cache.set(f"pwa_user:{device.client_token}", sess_user, timeout=86400 * 7)
        return JsonResponse({"ok": True, "token": device.client_token, "data": sess_user})

    # 2. Pre-auth bootstrap & license status
    device = _auth_client(request)
    if cmd == "get_bootstrap_info":
        companies = []
        current_user = None
        if device:
            current_user = cache.get(f"pwa_user:{device.client_token}")
            conn = _open_ro(device.tenant)
            if conn:
                try:
                    companies = _safe_rows(conn, "SELECT * FROM companies ORDER BY id ASC")
                finally:
                    conn.close()
        return JsonResponse(
            {
                "ok": True,
                "data": {
                    "hwid": device.device_id if device else "WEB-PWA",
                    "launch_mode": "erp",
                    "companies": companies,
                    "current_user": current_user,
                    "license": _license_dto(device.tenant if device else None),
                    "app_version": "1.0.0",
                },
            }
        )

    if cmd == "get_license_status":
        return JsonResponse({"ok": True, "data": _license_dto(device.tenant if device else None)})

    if cmd == "get_network_status":
        return JsonResponse(
            {
                "ok": True,
                "data": {
                    "mode": "STANDALONE",
                    "server_port": 4850,
                    "server_url": "",
                    "pin": "",
                    "auto_sync_sec": 5,
                    "local_ip": "Bulut",
                    "server_running": False,
                    "db_revision": device.tenant.db_revision if device else 0,
                    "last_sync_at": None,
                    "status_message": "Bulut Web (PWA) Modu",
                },
            }
        )

    if cmd == "get_cloud_relay_status":
        t = device.tenant if device else None
        if device:
            RelayDevice.objects.filter(id=device.id).update(last_seen=timezone.now())
        qcnt = t.operations.filter(status=RelayOperation.STATUS_QUEUED).count() if t else 0
        outdated, h_ver, s_ver = is_host_outdated(t.id) if t else (False, "", getattr(settings, "RELAY_APP_VERSION", "1.0.0"))
        return JsonResponse(
            {
                "ok": True,
                "data": {
                    "role": "CLIENT" if t else "OFF",
                    "relay_url": "https://horeca.skywolfecosystem.com",
                    "business_code": t.business_code if t else "",
                    "pin_code": "",
                    "company_name": t.company_name if t else "",
                    "host_online": t.is_host_online if t else False,
                    "db_revision": t.db_revision if t else 0,
                    "queued_count": qcnt,
                    "local_outbox_count": 0,
                    "connected_clients": 0,
                    "host_version": h_ver,
                    "server_version": s_ver,
                    "update_required": outdated,
                    "last_sync_at": t.snapshot_updated_at.strftime("%H:%M:%S") if (t and t.snapshot_updated_at) else None,
                    "status_message": (
                        f"Bulut Bağlı — {t.company_name} ({'Ana PC Çevrimiçi' if t.is_host_online else 'Kuyruk Modu'})"
                        if t
                        else "Bulut bağlı değil"
                    ),
                },
            }
        )

    if cmd == "cloud_relay_sync_now":
        return JsonResponse({"ok": True, "data": "Güncel"})

    if cmd in HOST_ONLY_COMMANDS:
        return JsonResponse(
            {"ok": False, "error": "Bu işlem güvenlik nedeniyle yalnızca Ana Bilgisayar üzerinden yapılabilir."},
            status=403,
        )

    if not device:
        return JsonResponse({"ok": False, "error": "Oturum geçersiz. Lütfen giriş yapın."}, status=401)

    tenant = device.tenant
    conn = _open_ro(tenant)
    if conn is None:
        return JsonResponse({"ok": False, "error": "Ana bilgisayar veritabanı henüz buluta yüklenmedi."}, status=404)

    try:
        # ---- HORECA PIN QUICK SWITCH ----
        if cmd == "switch_user_by_pin":
            pin_val = str(args.get("pin") or args.get("pin_code") or "").strip()
            if not pin_val:
                return JsonResponse({"ok": False, "error": "PIN kodu boş olamaz."}, status=400)
            row = conn.execute(
                "SELECT * FROM users WHERE company_id=? AND is_active=1 AND pin_code=? LIMIT 1",
                (cid, pin_val),
            ).fetchone()
            if not row:
                return JsonResponse({"ok": False, "error": "Geçersiz personel PIN kodu."}, status=401)
            sess_user = _session_user_from_row(conn, row, tenant.company_name)
            cache.set(f"pwa_user:{device.client_token}", sess_user, timeout=86400 * 7)
            return JsonResponse({"ok": True, "data": sess_user})

        # ---- HORECA OPEN EXISTING TABLE ORDER IMMEDIATELY (NO QUEUE NEEDED) ----
        if cmd == "open_or_get_table_order":
            tid = int(args.get("tableId") or args.get("table_id") or 0)
            if tid > 0:
                existing_dto = find_open_table_order_dto(conn, cid, tid)
                if existing_dto:
                    return JsonResponse({"ok": True, "data": existing_dto})

        # ---- HORECA / RESTORAN READ COMMANDS ----
        handled_horeca, horeca_data = handle_horeca_read_command(conn, cmd, args, cid)
        if handled_horeca:
            return JsonResponse({"ok": True, "data": horeca_data})

        # ---- DASHBOARD ----
        if cmd == "get_dashboard_snapshot":
            month_prefix = date.today().strftime("%Y-%m")
            monthly_sales = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM invoices WHERE company_id=? AND status!='IPTAL' AND invoice_type='SATIS' AND invoice_date LIKE ?", (cid, f"{month_prefix}%"))
            monthly_purchases = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM invoices WHERE company_id=? AND status!='IPTAL' AND invoice_type='ALIS' AND invoice_date LIKE ?", (cid, f"{month_prefix}%"))
            cash_t = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(balance AS REAL)),0) FROM cash_registers WHERE company_id=?", (cid,))
            bank_t = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(balance AS REAL)),0) FROM bank_accounts WHERE company_id=?", (cid,))
            rec = _safe_scalar(conn, "SELECT COALESCE(SUM(b),0) FROM (SELECT SUM(CAST(debit AS REAL)-CAST(credit AS REAL)) b FROM customer_movements WHERE company_id=? GROUP BY customer_id HAVING b>0)", (cid,))
            pay = _safe_scalar(conn, "SELECT COALESCE(SUM(-b),0) FROM (SELECT SUM(CAST(debit AS REAL)-CAST(credit AS REAL)) b FROM customer_movements WHERE company_id=? GROUP BY customer_id HAVING b<0)", (cid,))
            today_str = date.today().isoformat()
            pos_today = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM pos_sales WHERE company_id=? AND sale_date LIKE ?", (cid, f"{today_str}%"))

            stocks = _safe_rows(
                conn,
                """SELECT s.*, CAST(s.purchase_price AS REAL) AS purchase_price, CAST(s.sale_price AS REAL) AS sale_price,
                   CAST(s.vat_rate AS REAL) AS vat_rate, CAST(s.min_stock AS REAL) AS min_stock, CAST(s.max_stock AS REAL) AS max_stock,
                   COALESCE((SELECT SUM(sm.direction * CAST(sm.quantity AS REAL)) FROM stock_movements sm WHERE sm.stock_id=s.id AND sm.company_id=s.company_id), 0) AS current_qty
                   FROM stocks s WHERE s.company_id=? AND s.is_active=1""",
                (cid,),
            )
            low_stocks = [s for s in stocks if _f(s["min_stock"]) > 0 and _f(s["current_qty"]) <= _f(s["min_stock"])][:12]
            cat_map = {}
            for s in stocks:
                c = s.get("category") or "Genel"
                cat_map[c] = cat_map.get(c, 0.0) + max(0.0, _f(s["current_qty"])) * _f(s["sale_price"])

            labels, s_series, p_series = [], [], []
            today = date.today()
            for i in range(5, -1, -1):
                m_dt = (today.replace(day=1) - timedelta(days=i * 30))
                ym = m_dt.strftime("%Y-%m")
                labels.append(ym)
                s_series.append(round(_f(conn.execute("SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM invoices WHERE company_id=? AND status!='IPTAL' AND invoice_type='SATIS' AND invoice_date LIKE ?", (cid, f"{ym}%")).fetchone()[0]), 2))
                p_series.append(round(_f(conn.execute("SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM invoices WHERE company_id=? AND status!='IPTAL' AND invoice_type='ALIS' AND invoice_date LIKE ?", (cid, f"{ym}%")).fetchone()[0]), 2))

            recent_inv = _safe_rows(
                conn,
                """SELECT i.*, CAST(i.subtotal AS REAL) AS subtotal, CAST(i.discount_total AS REAL) AS discount_total,
                   CAST(i.vat_total AS REAL) AS vat_total, CAST(i.withholding_total AS REAL) AS withholding_total,
                   CAST(i.grand_total AS REAL) AS grand_total, CAST(i.paid_amount AS REAL) AS paid_amount,
                   COALESCE(c.title,'-') AS customer_title, COALESCE(c.title,'-') AS customer_name
                   FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id
                   WHERE i.company_id=? ORDER BY i.id DESC LIMIT 10""",
                (cid,),
            )
            for inv in recent_inv:
                inv["lines"] = []
            recent_audit = _safe_rows(conn, "SELECT * FROM audit_logs WHERE company_id=? ORDER BY id DESC LIMIT 15", (cid,))

            return JsonResponse(
                {
                    "ok": True,
                    "data": {
                        "monthly_sales": round(monthly_sales, 2),
                        "monthly_purchases": round(monthly_purchases, 2),
                        "total_cash_bank": round(cash_t + bank_t, 2),
                        "total_receivables": round(rec, 2),
                        "total_payables": round(pay, 2),
                        "pos_today_sales": round(pos_today, 2),
                        "low_stock_count": len(low_stocks),
                        "overdue_invoices_count": 0,
                        "pending_approvals_count": 0,
                        "active_production_count": 0,
                        "monthly_series_labels": labels,
                        "monthly_sales_series": s_series,
                        "monthly_purchase_series": p_series,
                        "category_labels": list(cat_map.keys())[:8],
                        "category_values": [round(v, 2) for v in list(cat_map.values())[:8]],
                        "low_stock_items": low_stocks,
                        "recent_invoices": recent_inv,
                        "recent_audit": recent_audit,
                    },
                }
            )

        # ---- INVENTORY & WAREHOUSES ----
        if cmd == "list_stocks":
            rows = _safe_rows(
                conn,
                """SELECT s.*, CAST(s.purchase_price AS REAL) AS purchase_price, CAST(s.sale_price AS REAL) AS sale_price,
                   CAST(s.vat_rate AS REAL) AS vat_rate, CAST(s.min_stock AS REAL) AS min_stock, CAST(s.max_stock AS REAL) AS max_stock,
                   COALESCE((SELECT SUM(sm.direction * CAST(sm.quantity AS REAL)) FROM stock_movements sm WHERE sm.stock_id=s.id AND sm.company_id=s.company_id), 0) AS current_qty
                   FROM stocks s WHERE s.company_id=? ORDER BY s.name ASC""",
                (cid,),
            )
            for r in rows:
                r["track_lot"] = bool(r.get("track_lot"))
                r["is_active"] = bool(r.get("is_active", 1))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_warehouses":
            rows = _safe_rows(conn, "SELECT * FROM warehouses WHERE company_id=? ORDER BY id ASC", (cid,))
            for r in rows:
                r["is_default"] = bool(r.get("is_default"))
                r["is_active"] = bool(r.get("is_active", 1))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_stock_categories":
            rows = _safe_rows(conn, "SELECT * FROM stock_categories WHERE company_id=? ORDER BY name ASC", (cid,))
            if not rows:
                cats = _safe_rows(conn, "SELECT DISTINCT category AS name FROM stocks WHERE company_id=? AND category!=''", (cid,))
                rows = [{"id": i + 1, "company_id": cid, "name": c["name"]} for i, c in enumerate(cats)]
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_stock_movements":
            rows = _safe_rows(
                conn,
                """SELECT sm.*, s.code AS stock_code, s.name AS stock_name, w.name AS warehouse_name,
                   CAST(sm.quantity AS REAL) AS quantity, CAST(sm.unit_price AS REAL) AS unit_price
                   FROM stock_movements sm LEFT JOIN stocks s ON s.id=sm.stock_id LEFT JOIN warehouses w ON w.id=sm.warehouse_id
                   WHERE sm.company_id=? ORDER BY sm.id DESC LIMIT 200""",
                (cid,),
            )
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "get_warehouse_stock_summary":
            rows = _safe_rows(
                conn,
                """SELECT sm.warehouse_id, w.name AS warehouse_name, sm.stock_id, s.code AS stock_code, s.name AS stock_name, s.unit,
                   SUM(sm.direction * CAST(sm.quantity AS REAL)) AS quantity,
                   SUM(sm.direction * CAST(sm.quantity AS REAL)) * CAST(s.purchase_price AS REAL) AS stock_value
                   FROM stock_movements sm JOIN stocks s ON s.id=sm.stock_id JOIN warehouses w ON w.id=sm.warehouse_id
                   WHERE sm.company_id=? GROUP BY sm.warehouse_id, sm.stock_id""",
                (cid,),
            )
            return JsonResponse({"ok": True, "data": rows})

        # ---- CUSTOMERS ----
        if cmd == "list_customers":
            rows = _safe_rows(
                conn,
                """SELECT c.*, CAST(c.credit_limit AS REAL) AS credit_limit, CAST(c.risk_limit AS REAL) AS risk_limit,
                   COALESCE((SELECT SUM(CAST(m.debit AS REAL)) FROM customer_movements m WHERE m.customer_id=c.id AND m.company_id=c.company_id), 0) AS total_debit,
                   COALESCE((SELECT SUM(CAST(m.credit AS REAL)) FROM customer_movements m WHERE m.customer_id=c.id AND m.company_id=c.company_id), 0) AS total_credit,
                   COALESCE((SELECT SUM(CAST(m.debit AS REAL) - CAST(m.credit AS REAL)) FROM customer_movements m WHERE m.customer_id=c.id AND m.company_id=c.company_id), 0) AS balance
                   FROM customers c WHERE c.company_id=? ORDER BY c.title ASC""",
                (cid,),
            )
            for r in rows:
                r["is_locked"] = bool(r.get("is_locked"))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "get_customer_statement":
            cust_id = int(args.get("customerId") or args.get("customer_id") or 0)
            rows = _safe_rows(
                conn,
                "SELECT *, CAST(debit AS REAL) AS debit, CAST(credit AS REAL) AS credit FROM customer_movements WHERE company_id=? AND customer_id=? ORDER BY movement_date ASC, id ASC",
                (cid, cust_id),
            )
            bal = 0.0
            for r in rows:
                bal += _f(r["debit"]) - _f(r["credit"])
                r["running_balance"] = round(bal, 2)
            return JsonResponse({"ok": True, "data": rows})

        # ---- INVOICES ----
        if cmd == "list_invoices":
            rows = _safe_rows(
                conn,
                """SELECT i.*, CAST(i.exchange_rate AS REAL) AS exchange_rate, CAST(i.subtotal AS REAL) AS subtotal,
                   CAST(i.discount_total AS REAL) AS discount_total, CAST(i.vat_total AS REAL) AS vat_total,
                   CAST(i.withholding_total AS REAL) AS withholding_total, CAST(i.grand_total AS REAL) AS grand_total,
                   CAST(i.paid_amount AS REAL) AS paid_amount, COALESCE(c.title,'-') AS customer_title,
                   COALESCE(c.title,'-') AS customer_name, COALESCE(w.name,'-') AS warehouse_name
                   FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id LEFT JOIN warehouses w ON w.id=i.warehouse_id
                   WHERE i.company_id=? ORDER BY i.id DESC LIMIT 200""",
                (cid,),
            )
            for inv in rows:
                inv["lines"] = _safe_rows(
                    conn,
                    """SELECT *, CAST(quantity AS REAL) AS quantity, CAST(unit_price AS REAL) AS unit_price,
                       CAST(discount_rate AS REAL) AS discount_rate, CAST(discount_amount AS REAL) AS discount_amount,
                       CAST(net_amount AS REAL) AS net_amount, CAST(vat_rate AS REAL) AS vat_rate,
                       CAST(vat_amount AS REAL) AS vat_amount, CAST(withholding_rate AS REAL) AS withholding_rate,
                       CAST(withholding_amount AS REAL) AS withholding_amount, CAST(line_total AS REAL) AS line_total
                       FROM invoice_lines WHERE invoice_id=?""",
                    (inv["id"],),
                )
            return JsonResponse({"ok": True, "data": rows})

        # ---- FINANCE ----
        if cmd == "list_cash_registers":
            rows = _safe_rows(conn, "SELECT *, CAST(balance AS REAL) AS balance FROM cash_registers WHERE company_id=? ORDER BY id ASC", (cid,))
            for r in rows:
                r["is_default"] = bool(r.get("is_default"))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_cash_movements":
            rows = _safe_rows(
                conn,
                """SELECT m.*, r.name AS cash_register_name, COALESCE(c.title,'') AS customer_title,
                   CAST(m.incoming AS REAL) AS incoming, CAST(m.outgoing AS REAL) AS outgoing
                   FROM cash_movements m LEFT JOIN cash_registers r ON r.id=m.cash_register_id LEFT JOIN customers c ON c.id=m.customer_id
                   WHERE m.company_id=? ORDER BY m.id DESC LIMIT 200""",
                (cid,),
            )
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_bank_accounts":
            rows = _safe_rows(conn, "SELECT *, CAST(balance AS REAL) AS balance FROM bank_accounts WHERE company_id=? ORDER BY id ASC", (cid,))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_bank_movements":
            rows = _safe_rows(
                conn,
                """SELECT m.*, b.bank_name, CAST(m.incoming AS REAL) AS incoming, CAST(m.outgoing AS REAL) AS outgoing
                   FROM bank_movements m LEFT JOIN bank_accounts b ON b.id=m.bank_account_id
                   WHERE m.company_id=? ORDER BY m.id DESC LIMIT 200""",
                (cid,),
            )
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_expenses":
            rows = _safe_rows(conn, "SELECT *, CAST(amount AS REAL) AS amount, CAST(vat_rate AS REAL) AS vat_rate FROM expenses WHERE company_id=? ORDER BY id DESC LIMIT 200", (cid,))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_cheques":
            rows = _safe_rows(conn, "SELECT *, CAST(amount AS REAL) AS amount FROM cheques WHERE company_id=? ORDER BY id DESC LIMIT 200", (cid,))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "get_financial_followup":
            today_d = date.today()
            cash_t = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(balance AS REAL)),0) FROM cash_registers WHERE company_id=?", (cid,))
            bank_t = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(balance AS REAL)),0) FROM bank_accounts WHERE company_id=?", (cid,))
            liquid = round(cash_t + bank_t, 2)

            inv_rows = _safe_rows(
                conn,
                """SELECT i.id, i.invoice_no, i.invoice_type, i.customer_id,
                   COALESCE(c.code,'') AS customer_code, COALESCE(c.title,'-') AS customer_title,
                   COALESCE(c.account_type,'MUSTERI') AS account_type,
                   i.invoice_date, i.due_date,
                   CAST(i.grand_total AS REAL) AS grand_total,
                   CAST(i.paid_amount AS REAL) AS paid_amount
                   FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id
                   WHERE i.company_id=? AND i.status!='IPTAL' AND i.invoice_type IN ('SATIS','ALIS')""",
                (cid,),
            )

            upcoming_rec, overdue_rec, upcoming_pay, overdue_pay = [], [], [], []
            total_rec = overdue_rec_sum = total_pay = overdue_pay_sum = 0.0
            cust_aging_map, supp_aging_map = {}, {}

            for r in inv_rows:
                rem = round(_f(r["grand_total"]) - _f(r["paid_amount"]), 2)
                if rem <= 0.01:
                    continue
                try:
                    due_d = date.fromisoformat(str(r["due_date"])[:10])
                except Exception:
                    due_d = today_d
                days_diff = (due_d - today_d).days
                if days_diff >= 0:
                    bucket, slabel = "VADESI_GELMEMIS", f"{days_diff} gün kaldı"
                elif days_diff >= -30:
                    bucket, slabel = "0_30_GECIKMIS", f"{-days_diff} gün gecikmiş"
                elif days_diff >= -60:
                    bucket, slabel = "31_60_GECIKMIS", f"{-days_diff} gün gecikmiş"
                elif days_diff >= -90:
                    bucket, slabel = "61_90_GECIKMIS", f"{-days_diff} gün gecikmiş"
                else:
                    bucket, slabel = "90_PLUS_GECIKMIS", f"{-days_diff} gün gecikmiş"

                item = {
                    "invoice_id": r["id"],
                    "invoice_no": r["invoice_no"],
                    "invoice_type": r["invoice_type"],
                    "customer_id": r["customer_id"],
                    "customer_code": r["customer_code"],
                    "customer_title": r["customer_title"],
                    "invoice_date": r["invoice_date"],
                    "due_date": r["due_date"],
                    "days_diff": days_diff,
                    "grand_total": round(_f(r["grand_total"]), 2),
                    "paid_amount": round(_f(r["paid_amount"]), 2),
                    "remaining_amount": rem,
                    "aging_bucket": bucket,
                    "status_label": slabel,
                }

                is_sale = r["invoice_type"] == "SATIS"
                target_map = cust_aging_map if is_sale else supp_aging_map
                ag = target_map.setdefault(
                    r["customer_id"],
                    {
                        "customer_id": r["customer_id"],
                        "customer_code": r["customer_code"],
                        "customer_title": r["customer_title"],
                        "account_type": r["account_type"],
                        "not_due": 0.0,
                        "d0_30": 0.0,
                        "d31_60": 0.0,
                        "d61_90": 0.0,
                        "d90_plus": 0.0,
                        "total_open": 0.0,
                    },
                )
                if days_diff >= 0:
                    ag["not_due"] = round(ag["not_due"] + rem, 2)
                elif days_diff >= -30:
                    ag["d0_30"] = round(ag["d0_30"] + rem, 2)
                elif days_diff >= -60:
                    ag["d31_60"] = round(ag["d31_60"] + rem, 2)
                elif days_diff >= -90:
                    ag["d61_90"] = round(ag["d61_90"] + rem, 2)
                else:
                    ag["d90_plus"] = round(ag["d90_plus"] + rem, 2)
                ag["total_open"] = round(ag["total_open"] + rem, 2)

                if is_sale:
                    total_rec += rem
                    if days_diff < 0:
                        overdue_rec_sum += rem
                        overdue_rec.append(item)
                    else:
                        upcoming_rec.append(item)
                else:
                    total_pay += rem
                    if days_diff < 0:
                        overdue_pay_sum += rem
                        overdue_pay.append(item)
                    else:
                        upcoming_pay.append(item)

            cheques = _safe_rows(conn, "SELECT *, CAST(amount AS REAL) AS amount FROM cheques WHERE company_id=? ORDER BY due_date ASC LIMIT 100", (cid,))
            cashflow = []
            for h in (7, 30, 60, 90):
                exp_in = round(sum(x["remaining_amount"] for x in upcoming_rec if x["days_diff"] <= h), 2)
                exp_out = round(sum(x["remaining_amount"] for x in upcoming_pay if x["days_diff"] <= h), 2)
                net_p = round(exp_in - exp_out, 2)
                cashflow.append(
                    {
                        "horizon_days": h,
                        "expected_inflows": exp_in,
                        "expected_outflows": exp_out,
                        "cheque_inflows": 0.0,
                        "cheque_outflows": 0.0,
                        "net_projection": net_p,
                        "projected_liquid_balance": round(liquid + net_p, 2),
                    }
                )

            all_custs = _safe_rows(
                conn,
                """SELECT c.*, CAST(c.credit_limit AS REAL) AS credit_limit, CAST(c.risk_limit AS REAL) AS risk_limit,
                   COALESCE((SELECT SUM(CAST(m.debit AS REAL)) FROM customer_movements m WHERE m.customer_id=c.id AND m.company_id=c.company_id), 0) AS total_debit,
                   COALESCE((SELECT SUM(CAST(m.credit AS REAL)) FROM customer_movements m WHERE m.customer_id=c.id AND m.company_id=c.company_id), 0) AS total_credit,
                   COALESCE((SELECT SUM(CAST(m.debit AS REAL) - CAST(m.credit AS REAL)) FROM customer_movements m WHERE m.customer_id=c.id AND m.company_id=c.company_id), 0) AS balance
                   FROM customers c WHERE c.company_id=?""",
                (cid,),
            )
            risk_custs = [c for c in all_custs if bool(c.get("is_locked")) or (_f(c.get("risk_limit")) > 0 and _f(c.get("balance")) >= _f(c.get("risk_limit")) * 0.8)]
            recent_cols = _safe_rows(
                conn,
                """SELECT m.*, r.name AS cash_register_name, COALESCE(c.title,'') AS customer_title,
                   CAST(m.incoming AS REAL) AS incoming, CAST(m.outgoing AS REAL) AS outgoing
                   FROM cash_movements m LEFT JOIN cash_registers r ON r.id=m.cash_register_id LEFT JOIN customers c ON c.id=m.customer_id
                   WHERE m.company_id=? ORDER BY m.id DESC LIMIT 30""",
                (cid,),
            )

            return JsonResponse(
                {
                    "ok": True,
                    "data": {
                        "total_receivables": round(total_rec, 2),
                        "overdue_receivables": round(overdue_rec_sum, 2),
                        "total_payables": round(total_pay, 2),
                        "overdue_payables": round(overdue_pay_sum, 2),
                        "liquid_cash_bank": liquid,
                        "net_position": round(liquid + total_rec - total_pay, 2),
                        "upcoming_receivables": upcoming_rec,
                        "overdue_receivable_items": overdue_rec,
                        "upcoming_payables": upcoming_pay,
                        "overdue_payable_items": overdue_pay,
                        "customer_aging": list(cust_aging_map.values()),
                        "supplier_aging": list(supp_aging_map.values()),
                        "cashflow": cashflow,
                        "cheques_due": cheques,
                        "risk_customers": risk_custs,
                        "recent_collections": recent_cols,
                    },
                }
            )

        if cmd == "list_users":
            rows = _safe_rows(conn, "SELECT id, company_id, username, full_name, email, role, permissions_json, policy_json, is_active, last_login, created_at FROM users WHERE company_id=? ORDER BY id ASC", (cid,))
            for r in rows:
                r["is_active"] = bool(r.get("is_active", 1))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_audit_logs":
            rows = _safe_rows(conn, "SELECT * FROM audit_logs WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "get_system_health":
            tables = ["companies", "users", "stocks", "customers", "invoices", "cash_registers", "cash_movements", "bank_accounts"]
            counts = []
            for tb in tables:
                try:
                    c = conn.execute(f"SELECT COUNT(*) FROM {tb}").fetchone()[0]
                    counts.append([tb, c])
                except Exception:
                    pass
            return JsonResponse(
                {
                    "ok": True,
                    "data": {
                        "db_path": "Bulut Relay (Anlık Görüntü)",
                        "db_size_bytes": tenant.snapshot_size,
                        "integrity_status": "ok",
                        "journal_mode": "wal",
                        "foreign_keys_on": True,
                        "hwid": device.device_id,
                        "license_package": "Bulut ERP",
                        "active_modules": ALL_MODULES,
                        "table_counts": counts,
                    },
                }
            )

        if cmd == "list_printer_devices":
            return JsonResponse({"ok": True, "data": {"windows_printers": [], "com_ports": []}})

        if cmd in ("get_active_pos_session", "get_active_pos_shift"):
            rows = _safe_rows(
                conn,
                """SELECT *, CAST(opening_cash AS REAL) AS opening_cash, CAST(cash_sales AS REAL) AS cash_sales,
                   CAST(card_sales AS REAL) AS card_sales, CAST(credit_sales AS REAL) AS credit_sales,
                   CAST(returns_total AS REAL) AS returns_total, CAST(expected_cash AS REAL) AS expected_cash,
                   CAST(counted_cash AS REAL) AS counted_cash, CAST(variance AS REAL) AS variance
                   FROM pos_shifts WHERE company_id=? AND status='ACIK' ORDER BY id DESC LIMIT 1""",
                (cid,),
            )
            return JsonResponse({"ok": True, "data": rows[0] if rows else None})

        if cmd == "get_central_reports_snapshot":
            total_sales = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM invoices WHERE company_id=? AND status!='IPTAL' AND invoice_type='SATIS'", (cid,))
            total_purchases = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM invoices WHERE company_id=? AND status!='IPTAL' AND invoice_type='ALIS'", (cid,))
            total_expenses = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(amount AS REAL)),0) FROM expenses WHERE company_id=?", (cid,))
            total_pos_sales = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM pos_sales WHERE company_id=?", (cid,))
            stock_rows = _safe_rows(
                conn,
                """SELECT CAST(s.purchase_price AS REAL) AS pp,
                   COALESCE((SELECT SUM(sm.direction * CAST(sm.quantity AS REAL)) FROM stock_movements sm WHERE sm.stock_id=s.id AND sm.company_id=s.company_id), 0) AS qty
                   FROM stocks s WHERE s.company_id=? AND s.is_active=1""",
                (cid,),
            )
            total_stock_value = round(sum(max(0.0, _f(r["qty"])) * _f(r["pp"]) for r in stock_rows), 2)

            vat_rows = _safe_rows(
                conn,
                """SELECT CAST(il.vat_rate AS REAL) AS vat_rate, i.invoice_type,
                   SUM(CAST(il.net_amount AS REAL)) AS base_sum, SUM(CAST(il.vat_amount AS REAL)) AS vat_sum
                   FROM invoice_lines il JOIN invoices i ON i.id=il.invoice_id
                   WHERE i.company_id=? AND i.status!='IPTAL' AND i.invoice_type IN ('SATIS','ALIS')
                   GROUP BY il.vat_rate, i.invoice_type""",
                (cid,),
            )
            vat_map = {}
            for r in vat_rows:
                rate = round(_f(r["vat_rate"]), 2)
                entry = vat_map.setdefault(
                    rate,
                    {"vat_rate": rate, "sales_base": 0.0, "sales_vat": 0.0, "purchase_base": 0.0, "purchase_vat": 0.0},
                )
                if r["invoice_type"] == "SATIS":
                    entry["sales_base"] = round(entry["sales_base"] + _f(r["base_sum"]), 2)
                    entry["sales_vat"] = round(entry["sales_vat"] + _f(r["vat_sum"]), 2)
                else:
                    entry["purchase_base"] = round(entry["purchase_base"] + _f(r["base_sum"]), 2)
                    entry["purchase_vat"] = round(entry["purchase_vat"] + _f(r["vat_sum"]), 2)

            top_customers = _safe_rows(
                conn,
                """SELECT COALESCE(c.title,'-') AS title, COUNT(i.id) AS invoice_count,
                   ROUND(SUM(CAST(i.grand_total AS REAL)), 2) AS total_amount
                   FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id
                   WHERE i.company_id=? AND i.status!='IPTAL' AND i.invoice_type='SATIS'
                   GROUP BY i.customer_id ORDER BY total_amount DESC LIMIT 10""",
                (cid,),
            )
            top_suppliers = _safe_rows(
                conn,
                """SELECT COALESCE(c.title,'-') AS title, COUNT(i.id) AS invoice_count,
                   ROUND(SUM(CAST(i.grand_total AS REAL)), 2) AS total_amount
                   FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id
                   WHERE i.company_id=? AND i.status!='IPTAL' AND i.invoice_type='ALIS'
                   GROUP BY i.customer_id ORDER BY total_amount DESC LIMIT 10""",
                (cid,),
            )
            return JsonResponse(
                {
                    "ok": True,
                    "data": {
                        "total_sales": round(total_sales, 2),
                        "total_purchases": round(total_purchases, 2),
                        "gross_margin": round(total_sales - total_purchases, 2),
                        "total_expenses": round(total_expenses, 2),
                        "total_pos_sales": round(total_pos_sales, 2),
                        "total_stock_value": total_stock_value,
                        "vat_summary": sorted(vat_map.values(), key=lambda x: x["vat_rate"]),
                        "top_customers": top_customers,
                        "top_suppliers": top_suppliers,
                    },
                }
            )

        if cmd == "get_financial_statements":
            m_debit = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(debit AS REAL)),0) FROM journal_lines jl JOIN journal_vouchers jv ON jv.id=jl.voucher_id WHERE jv.company_id=?", (cid,))
            m_credit = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(credit AS REAL)),0) FROM journal_lines jl JOIN journal_vouchers jv ON jv.id=jl.voucher_id WHERE jv.company_id=?", (cid,))
            rev = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM invoices WHERE company_id=? AND status!='IPTAL' AND invoice_type='SATIS'", (cid,))
            exp = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(amount AS REAL)),0) FROM expenses WHERE company_id=?", (cid,)) + _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM invoices WHERE company_id=? AND status!='IPTAL' AND invoice_type='ALIS'", (cid,))
            cash_t = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(balance AS REAL)),0) FROM cash_registers WHERE company_id=?", (cid,))
            bank_t = _safe_scalar(conn, "SELECT COALESCE(SUM(CAST(balance AS REAL)),0) FROM bank_accounts WHERE company_id=?", (cid,))
            return JsonResponse(
                {
                    "ok": True,
                    "data": {
                        "total_assets": round(cash_t + bank_t, 2),
                        "total_liabilities_equity": round(cash_t + bank_t, 2),
                        "total_revenue": round(rev, 2),
                        "total_expense": round(exp, 2),
                        "net_income": round(rev - exp, 2),
                        "mizan_debit_sum": round(m_debit, 2),
                        "mizan_credit_sum": round(m_credit, 2),
                        "balanced": abs(m_debit - m_credit) < 0.01,
                    },
                }
            )

        if cmd == "get_integrator_config":
            return JsonResponse(
                {
                    "ok": True,
                    "data": {
                        "provider": "GIB_TEST",
                        "api_url": "",
                        "username": "",
                        "password": "",
                        "api_key": "",
                        "test_mode": True,
                    },
                }
            )

        if cmd == "get_fiscal_rollover_preview":
            return JsonResponse(
                {
                    "ok": True,
                    "data": {
                        "current_fiscal_year": date.today().year,
                        "next_fiscal_year": date.today().year + 1,
                        "open_invoices_count": 0,
                        "open_receivables": 0.0,
                        "open_payables": 0.0,
                        "stock_items_count": 0,
                        "warnings": [],
                    },
                }
            )

        if cmd in ("calculate_mrp", "get_asset_depreciation_schedule"):
            return JsonResponse({"ok": True, "data": []})

        if cmd == "calculate_inflation_adjustment":
            return JsonResponse(
                {
                    "ok": True,
                    "data": {"original_amount": 0.0, "adjusted_amount": 0.0, "difference": 0.0, "coefficient": 1.0},
                }
            )

        if cmd == "list_account_plan":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT * FROM account_plan WHERE company_id=? ORDER BY code ASC", (cid,))})

        if cmd == "list_journal_vouchers":
            rows = _safe_rows(conn, "SELECT *, CAST(total_debit AS REAL) AS total_debit, CAST(total_credit AS REAL) AS total_credit FROM journal_vouchers WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))
            for r in rows:
                r["lines"] = _safe_rows(conn, "SELECT *, CAST(debit AS REAL) AS debit, CAST(credit AS REAL) AS credit FROM journal_lines WHERE voucher_id=?", (r["id"],))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_exchange_rates":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT *, CAST(buying AS REAL) AS buying, CAST(selling AS REAL) AS selling FROM exchange_rates ORDER BY id DESC LIMIT 50")})

        if cmd == "list_pos_sales":
            rows = _safe_rows(conn, "SELECT *, CAST(subtotal AS REAL) AS subtotal, CAST(discount_total AS REAL) AS discount_total, CAST(vat_total AS REAL) AS vat_total, CAST(grand_total AS REAL) AS grand_total, CAST(cash_paid AS REAL) AS cash_paid, CAST(card_paid AS REAL) AS card_paid, CAST(credit_paid AS REAL) AS credit_paid FROM pos_sales WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))
            for r in rows:
                r["lines"] = _safe_rows(conn, "SELECT *, CAST(quantity AS REAL) AS quantity, CAST(unit_price AS REAL) AS unit_price, CAST(vat_rate AS REAL) AS vat_rate, CAST(line_total AS REAL) AS line_total FROM pos_sale_lines WHERE sale_id=?", (r["id"],))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_e_documents":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT *, CAST(grand_total AS REAL) AS grand_total FROM e_documents WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_boms":
            rows = _safe_rows(conn, "SELECT * FROM boms WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))
            for r in rows:
                r["items"] = _safe_rows(conn, "SELECT *, CAST(quantity AS REAL) AS quantity, CAST(scrap_rate AS REAL) AS scrap_rate FROM bom_items WHERE bom_id=?", (r["id"],))
            return JsonResponse({"ok": True, "data": rows})

        if cmd == "list_production_orders":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT *, CAST(planned_qty AS REAL) AS planned_qty, CAST(produced_qty AS REAL) AS produced_qty FROM production_orders WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_equipment":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT * FROM equipment WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_maintenance_orders":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT *, CAST(cost AS REAL) AS cost FROM maintenance_orders WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_document_templates":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT * FROM document_templates WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_numbering_series":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT * FROM numbering_series WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_label_templates":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT * FROM label_templates WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_qr_codes":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT * FROM qr_codes WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_crm_leads":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT *, CAST(expected_value AS REAL) AS expected_value FROM crm_leads WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_employees":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT *, CAST(gross_salary AS REAL) AS gross_salary FROM employees WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_fixed_assets":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT *, CAST(cost AS REAL) AS cost FROM fixed_assets WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_foreign_trade":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT *, CAST(amount AS REAL) AS amount, CAST(exchange_rate AS REAL) AS exchange_rate FROM foreign_trade_files WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_service_tickets":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT *, CAST(estimated_cost AS REAL) AS estimated_cost FROM service_tickets WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        if cmd == "list_approvals":
            return JsonResponse({"ok": True, "data": _safe_rows(conn, "SELECT * FROM approval_requests WHERE company_id=? ORDER BY id DESC LIMIT 100", (cid,))})

        # ---- MUTATING COMMANDS -> IDEMPOTENT OP QUEUE (with live sync-wait when Host online) ----
        if op_id:
            res = _queue_op(device, op_id, cmd, args, user_name)
            if res.get("status") == "REJECTED":
                return JsonResponse({"ok": False, "error": res.get("error") or "İşlem reddedildi."}, status=400)
            # For HORECA order mutations, re-open the refreshed snapshot and return the real HorecaOrderDto
            if cmd in HORECA_ORDER_MUTATION_COMMANDS:
                tenant.refresh_from_db()
                fresh_conn = _open_ro(tenant)
                if fresh_conn is not None:
                    try:
                        dto = resolve_order_dto_after_mutation(fresh_conn, cmd, args, cid)
                        if dto is not None:
                            return JsonResponse({"ok": True, "data": dto})
                    finally:
                        fresh_conn.close()
                # Host offline or snapshot still syncing: return error if opening new order so UI doesn't crash on undefined.items
                if not res.get("host_online"):
                    return JsonResponse(
                        {"ok": False, "error": "Ana cihaz çevrimdışı — işleminiz kuyruğa alındı, Ana PC çevrimiçi olunca yansıyacaktır."},
                        status=202,
                    )
            return JsonResponse({"ok": True, "data": res})

        # ---- GRACEFUL FALLBACK FOR OTHER LIST / READ COMMANDS ----
        if cmd.startswith("list_") or cmd.startswith("search_"):
            return JsonResponse({"ok": True, "data": []})

        return JsonResponse({"ok": True, "data": {}})
    finally:
        conn.close()

"""
SKYWOLF HORECA — Bulut Relay PWA RPC Okuma & Mutasyon DTO Katmani
Ana PC'nin yukledigi SQLite snapshot uzerinden tum HORECA ekranlarinin
canli okuma ve mutasyon sonrasi DTO yanitlarini (src/types/erp.ts ile %100 uyumlu) uretir.
"""

import json
from datetime import date, datetime


def _f(v) -> float:
    try:
        return float(v or 0)
    except Exception:
        return 0.0


def _i(v, default: int = 0) -> int:
    try:
        return int(v)
    except Exception:
        return default


def _parse_str_list(raw) -> list:
    if isinstance(raw, list):
        return [str(x) for x in raw]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
        except Exception:
            pass
    return []


def _rows(conn, sql: str, params=()):
    try:
        cur = conn.execute(sql, params)
        cols = [d[0] for d in (cur.description or [])]
        return [{cols[idx]: r[idx] for idx in range(len(cols))} for r in cur.fetchall()]
    except Exception:
        return []


def _one(conn, sql: str, params=()):
    try:
        cur = conn.execute(sql, params)
        row = cur.fetchone()
        if row is None:
            return None
        cols = [d[0] for d in (cur.description or [])]
        return {cols[idx]: row[idx] for idx in range(len(cols))}
    except Exception:
        return None


def build_order_dto(conn, order_row: dict) -> dict:
    oid = order_row["id"]
    items = _rows(
        conn,
        """
        SELECT i.*, COALESCE(s.name, '') AS station_name
        FROM horeca_order_items i
        LEFT JOIN horeca_kitchen_stations s ON s.id = i.station_id
        WHERE i.order_id = ?
        ORDER BY i.id ASC
        """,
        (oid,),
    )
    dto_items = []
    for it in items:
        qty = _f(it.get("qty"))
        unit_price = _f(it.get("unit_price"))
        is_comp = bool(it.get("is_complimentary"))
        line_total = 0.0 if (is_comp or it.get("kds_status") == "CANCELLED") else round(qty * unit_price, 2)
        dto_items.append(
            {
                "id": it["id"],
                "order_id": oid,
                "product_id": it.get("product_id"),
                "product_name": it.get("product_name") or "",
                "station_id": it.get("station_id"),
                "station_name": it.get("station_name") or "",
                "qty": qty,
                "unit_price": unit_price,
                "vat_rate": _f(it.get("vat_rate") or 10),
                "line_total": line_total,
                "modifiers": _parse_str_list(it.get("modifiers_json")),
                "note": it.get("note") or "",
                "kds_status": it.get("kds_status") or "NEW",
                "is_complimentary": is_comp,
                "cancel_reason": it.get("cancel_reason") or "",
                "cancelled_by": it.get("cancelled_by") or "",
                "printed_to_kitchen": bool(it.get("printed_to_kitchen")),
                "created_at": it.get("created_at") or "",
                "ready_at": it.get("ready_at"),
            }
        )

    payments = _rows(
        conn,
        "SELECT * FROM horeca_payments WHERE order_id = ? ORDER BY id ASC",
        (oid,),
    )
    dto_payments = [
        {
            "id": p["id"],
            "order_id": oid,
            "method": p.get("method") or "CASH",
            "amount": _f(p.get("amount")),
            "received_by": p.get("received_by") or "",
            "note": p.get("note") or "",
            "created_at": p.get("created_at") or "",
        }
        for p in payments
    ]

    grand_total = _f(order_row.get("grand_total"))
    paid_total = _f(order_row.get("paid_total"))
    remaining = round(max(0.0, grand_total - paid_total), 2)

    table_name = None
    if order_row.get("table_id"):
        trow = _one(conn, "SELECT name FROM horeca_tables WHERE id = ?", (order_row["table_id"],))
        if trow:
            table_name = trow["name"]

    courier_name = None
    if order_row.get("courier_id"):
        crow = _one(conn, "SELECT name FROM horeca_couriers WHERE id = ?", (order_row["courier_id"],))
        if crow:
            courier_name = crow["name"]

    return {
        "id": oid,
        "order_no": order_row.get("order_no") or "",
        "order_type": order_row.get("order_type") or "DINE_IN",
        "external_order_id": order_row.get("external_order_id") or "",
        "table_id": order_row.get("table_id"),
        "table_name": table_name,
        "guest_count": _i(order_row.get("guest_count"), 1),
        "customer_id": order_row.get("customer_id"),
        "customer_name": order_row.get("customer_name") or "",
        "customer_phone": order_row.get("customer_phone") or "",
        "delivery_address": order_row.get("delivery_address") or "",
        "delivery_note": order_row.get("delivery_note") or "",
        "payment_expectation": order_row.get("payment_expectation") or "CASH",
        "waiter_id": order_row.get("waiter_id"),
        "waiter_name": order_row.get("waiter_name") or "",
        "courier_id": order_row.get("courier_id"),
        "courier_name": courier_name,
        "delivery_status": order_row.get("delivery_status") or "PENDING",
        "status": order_row.get("status") or "OPEN",
        "subtotal": _f(order_row.get("subtotal")),
        "discount": _f(order_row.get("discount")),
        "service_fee": _f(order_row.get("service_fee")),
        "tax_total": _f(order_row.get("tax_total")),
        "grand_total": grand_total,
        "paid_total": paid_total,
        "remaining_total": remaining,
        "note": order_row.get("note") or "",
        "created_at": order_row.get("created_at") or "",
        "closed_at": order_row.get("closed_at"),
        "items": dto_items,
        "payments": dto_payments,
    }


def find_open_table_order_dto(conn, cid: int, table_id: int):
    row = _one(
        conn,
        "SELECT * FROM horeca_orders WHERE company_id=? AND table_id=? AND status IN ('OPEN','BILL_REQUESTED') ORDER BY id DESC LIMIT 1",
        (cid, table_id),
    )
    return build_order_dto(conn, row) if row else None


HORECA_ORDER_MUTATION_COMMANDS = {
    "open_or_get_table_order",
    "create_horeca_order",
    "add_horeca_order_items",
    "cancel_horeca_order_item",
    "toggle_horeca_item_complimentary",
    "update_horeca_item_note",
    "update_horeca_order_charges",
    "update_horeca_order_guest_count",
    "request_horeca_bill",
    "add_horeca_payment",
}


def resolve_order_dto_after_mutation(conn, cmd: str, args: dict, cid: int):
    """After a mutating HORECA order command is applied on Ana PC, fetch the fresh HorecaOrderDto from the updated snapshot."""
    req = args.get("req") if isinstance(args.get("req"), dict) else args
    if cmd == "open_or_get_table_order":
        tid = _i(args.get("tableId") or args.get("table_id") or req.get("table_id"))
        if tid > 0:
            dto = find_open_table_order_dto(conn, cid, tid)
            if dto:
                return dto
    elif cmd == "create_horeca_order":
        row = _one(conn, "SELECT * FROM horeca_orders WHERE company_id=? ORDER BY id DESC LIMIT 1", (cid,))
        if row:
            return build_order_dto(conn, row)
    elif cmd in ("cancel_horeca_order_item", "toggle_horeca_item_complimentary", "update_horeca_item_note"):
        item_id = _i(args.get("itemId") or args.get("item_id") or req.get("item_id"))
        if item_id > 0:
            irow = _one(conn, "SELECT order_id FROM horeca_order_items WHERE id=?", (item_id,))
            if irow:
                orow = _one(conn, "SELECT * FROM horeca_orders WHERE company_id=? AND id=?", (cid, irow["order_id"]))
                if orow:
                    return build_order_dto(conn, orow)
    else:
        oid = _i(args.get("orderId") or args.get("order_id") or req.get("order_id"))
        if oid > 0:
            orow = _one(conn, "SELECT * FROM horeca_orders WHERE company_id=? AND id=?", (cid, oid))
            if orow:
                return build_order_dto(conn, orow)
    return None


def _elapsed_minutes(ts_str: str) -> int:
    if not ts_str:
        return 0
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(ts_str[:19], fmt)
            return max(0, int((datetime.now() - dt).total_seconds() // 60))
        except Exception:
            continue
    return 0


def handle_horeca_read_command(conn, cmd: str, args: dict, cid: int):
    """
    Returns (handled: bool, payload_data).
    If handled is False, caller continues normal ERP / queue handling.
    """
    if cmd == "list_horeca_floor_plan":
        zones = _rows(
            conn,
            "SELECT id, name, sort_order, is_active FROM horeca_zones WHERE company_id=? AND is_active=1 ORDER BY sort_order ASC, id ASC",
            (cid,),
        )
        for z in zones:
            z["is_active"] = bool(z.get("is_active", 1))

        tables = _rows(
            conn,
            """
            SELECT t.id, t.zone_id, COALESCE(z.name, '') AS zone_name,
                   t.code, t.name, t.capacity, t.pos_x, t.pos_y, t.status
            FROM horeca_tables t
            LEFT JOIN horeca_zones z ON z.id = t.zone_id
            WHERE t.company_id = ?
            ORDER BY t.zone_id ASC, t.id ASC
            """,
            (cid,),
        )
        for t in tables:
            active_ord = _one(
                conn,
                """
                SELECT id, order_no, grand_total, waiter_name, guest_count, created_at
                FROM horeca_orders
                WHERE company_id = ? AND table_id = ? AND status IN ('OPEN', 'BILL_REQUESTED')
                ORDER BY id DESC LIMIT 1
                """,
                (cid, t["id"]),
            )
            if active_ord:
                cnt_row = _one(
                    conn,
                    "SELECT COUNT(*) AS c FROM horeca_order_items WHERE order_id=? AND kds_status!='CANCELLED'",
                    (active_ord["id"],),
                )
                t["active_order_id"] = active_ord["id"]
                t["active_order_no"] = active_ord["order_no"]
                t["active_total"] = _f(active_ord.get("grand_total"))
                t["waiter_name"] = active_ord.get("waiter_name") or None
                t["item_count"] = _i((cnt_row or {}).get("c"), 0)
                t["guest_count"] = _i(active_ord.get("guest_count"), 1)
                t["opened_at"] = active_ord.get("created_at")
            else:
                t["active_order_id"] = None
                t["active_order_no"] = None
                t["active_total"] = 0.0
                t["waiter_name"] = None
                t["item_count"] = 0
                t["guest_count"] = 0
                t["opened_at"] = None
        return True, {"zones": zones, "tables": tables}

    if cmd == "list_horeca_menu_products":
        rows = _rows(
            conn,
            """
            SELECT s.id AS product_id, s.code, s.name, COALESCE(s.category, 'Genel') AS category,
                   COALESCE(s.unit, 'ADET') AS unit,
                   CAST(s.sale_price AS REAL) AS sale_price, CAST(s.vat_rate AS REAL) AS vat_rate,
                   COALESCE(s.image_url, '') AS image_url,
                   m.station_id, COALESCE(st.name, '') AS station_name,
                   COALESCE(m.prep_time_min, 10) AS prep_time_min,
                   COALESCE(m.modifiers_json, '[]') AS modifiers_json,
                   COALESCE(m.is_available_online, 1) AS is_available_online
            FROM stocks s
            LEFT JOIN horeca_product_meta m ON m.product_id = s.id
            LEFT JOIN horeca_kitchen_stations st ON st.id = m.station_id
            WHERE s.company_id = ? AND COALESCE(s.is_active, 1) = 1
            ORDER BY s.category ASC, s.name ASC
            """,
            (cid,),
        )
        out = []
        for r in rows:
            out.append(
                {
                    "product_id": r["product_id"],
                    "code": r.get("code") or "",
                    "name": r.get("name") or "",
                    "category": r.get("category") or "Genel",
                    "unit": r.get("unit") or "ADET",
                    "sale_price": _f(r.get("sale_price")),
                    "vat_rate": _f(r.get("vat_rate") or 10),
                    "station_id": r.get("station_id"),
                    "station_name": r.get("station_name") or "",
                    "prep_time_min": _i(r.get("prep_time_min"), 10),
                    "modifiers": _parse_str_list(r.get("modifiers_json")),
                    "is_available_online": bool(r.get("is_available_online", 1)),
                    "image_url": r.get("image_url") or "",
                }
            )
        return True, out

    if cmd == "list_horeca_active_orders":
        ords = _rows(
            conn,
            "SELECT * FROM horeca_orders WHERE company_id=? AND status IN ('OPEN','BILL_REQUESTED') ORDER BY id DESC LIMIT 100",
            (cid,),
        )
        return True, [build_order_dto(conn, o) for o in ords]

    if cmd == "get_horeca_order_detail":
        oid = _i(args.get("order_id") or args.get("orderId"))
        row = _one(conn, "SELECT * FROM horeca_orders WHERE company_id=? AND id=?", (cid, oid))
        return True, (build_order_dto(conn, row) if row else None)

    if cmd == "list_horeca_stations":
        rows = _rows(
            conn,
            "SELECT * FROM horeca_kitchen_stations WHERE company_id=? ORDER BY id ASC",
            (cid,),
        )
        for r in rows:
            r["is_active"] = bool(r.get("is_active", 1))
        return True, rows

    if cmd == "list_horeca_kds_queue":
        station_id = args.get("station_id") or args.get("stationId")
        include_served = bool(args.get("include_served") or args.get("includeServed"))
        statuses = "('NEW','PREPARING','READY','SERVED')" if include_served else "('NEW','PREPARING','READY')"
        sql = f"""
            SELECT i.*, o.order_no, o.order_type, o.waiter_name, o.customer_name, o.note AS order_note,
                   o.created_at AS order_created_at,
                   COALESCE(t.name, o.customer_name, o.order_type) AS table_name,
                   COALESCE(st.name, 'Genel Mutfak') AS station_name,
                   COALESCE(st.warn_minutes, 10) AS warn_minutes,
                   COALESCE(st.critical_minutes, 20) AS critical_minutes
            FROM horeca_order_items i
            JOIN horeca_orders o ON o.id = i.order_id
            LEFT JOIN horeca_tables t ON t.id = o.table_id
            LEFT JOIN horeca_kitchen_stations st ON st.id = i.station_id
            WHERE o.company_id = ? AND o.status IN ('OPEN','BILL_REQUESTED') AND i.kds_status IN {statuses}
        """
        params = [cid]
        if station_id:
            sql += " AND i.station_id = ?"
            params.append(_i(station_id))
        sql += " ORDER BY o.id ASC, i.id ASC"
        raw = _rows(conn, sql, tuple(params))

        tickets = {}
        for r in raw:
            key = r["order_id"]
            elapsed = _elapsed_minutes(r.get("created_at") or r.get("order_created_at") or "")
            warn_m = _i(r.get("warn_minutes"), 10)
            crit_m = _i(r.get("critical_minutes"), 20)
            level = "RED" if elapsed >= crit_m else ("YELLOW" if elapsed >= warn_m else "GREEN")
            if key not in tickets:
                tickets[key] = {
                    "order_id": r["order_id"],
                    "order_no": r["order_no"],
                    "order_type": r["order_type"],
                    "table_name": r["table_name"],
                    "waiter_name": r.get("waiter_name") or "",
                    "customer_name": r.get("customer_name") or "",
                    "order_note": r.get("order_note") or "",
                    "created_at": r.get("order_created_at") or "",
                    "elapsed_minutes": elapsed,
                    "warn_minutes": warn_m,
                    "critical_minutes": crit_m,
                    "alert_level": level,
                    "items": [],
                }
            tickets[key]["elapsed_minutes"] = max(tickets[key]["elapsed_minutes"], elapsed)
            tickets[key]["items"].append(
                {
                    "item_id": r["id"],
                    "product_name": r.get("product_name") or "",
                    "qty": _f(r.get("qty")),
                    "station_id": r.get("station_id"),
                    "station_name": r["station_name"],
                    "modifiers": _parse_str_list(r.get("modifiers_json")),
                    "note": r.get("note") or "",
                    "kds_status": r.get("kds_status") or "NEW",
                    "is_complimentary": bool(r.get("is_complimentary")),
                    "elapsed_minutes": elapsed,
                    "created_at": r.get("created_at") or "",
                    "ready_at": r.get("ready_at"),
                }
            )
        return True, list(tickets.values())

    if cmd == "get_horeca_kds_metrics":
        pending = _one(
            conn,
            "SELECT COUNT(*) AS c FROM horeca_order_items i JOIN horeca_orders o ON o.id=i.order_id WHERE o.company_id=? AND o.status IN ('OPEN','BILL_REQUESTED') AND i.kds_status='NEW'",
            (cid,),
        )
        preparing = _one(
            conn,
            "SELECT COUNT(*) AS c FROM horeca_order_items i JOIN horeca_orders o ON o.id=i.order_id WHERE o.company_id=? AND o.status IN ('OPEN','BILL_REQUESTED') AND i.kds_status='PREPARING'",
            (cid,),
        )
        ready = _one(
            conn,
            "SELECT COUNT(*) AS c FROM horeca_order_items i JOIN horeca_orders o ON o.id=i.order_id WHERE o.company_id=? AND o.status IN ('OPEN','BILL_REQUESTED') AND i.kds_status='READY'",
            (cid,),
        )
        active_t = _one(
            conn,
            "SELECT COUNT(DISTINCT o.id) AS c FROM horeca_order_items i JOIN horeca_orders o ON o.id=i.order_id WHERE o.company_id=? AND o.status IN ('OPEN','BILL_REQUESTED') AND i.kds_status IN ('NEW','PREPARING','READY')",
            (cid,),
        )
        return True, {
            "active_ticket_count": _i((active_t or {}).get("c")),
            "new_items_count": _i((pending or {}).get("c")),
            "preparing_items_count": _i((preparing or {}).get("c")),
            "ready_items_count": _i((ready or {}).get("c")),
            "delayed_tickets_count": 0,
            "avg_prep_minutes_today": 0.0,
        }

    if cmd == "list_horeca_couriers":
        return True, _rows(conn, "SELECT * FROM horeca_couriers WHERE company_id=? ORDER BY id ASC", (cid,))

    if cmd == "list_horeca_delivery_orders":
        include_delivered = bool(args.get("include_delivered") or args.get("includeDelivered"))
        if include_delivered:
            ords = _rows(
                conn,
                """
                SELECT * FROM horeca_orders
                WHERE company_id=? AND order_type IN ('DELIVERY','TAKEAWAY','YEMEKSEPETI','GETIR','TRENDYOL','MIGROS')
                ORDER BY id DESC LIMIT 100
                """,
                (cid,),
            )
        else:
            ords = _rows(
                conn,
                """
                SELECT * FROM horeca_orders
                WHERE company_id=?
                  AND order_type IN ('DELIVERY','TAKEAWAY','YEMEKSEPETI','GETIR','TRENDYOL','MIGROS')
                  AND status NOT IN ('CANCELLED')
                  AND delivery_status NOT IN ('DELIVERED','RETURNED')
                ORDER BY id DESC LIMIT 100
                """,
                (cid,),
            )
        return True, [build_order_dto(conn, o) for o in ords]

    if cmd == "list_horeca_delivery_logs":
        oid = _i(args.get("order_id") or args.get("orderId"))
        return True, _rows(conn, "SELECT * FROM horeca_delivery_logs WHERE order_id=? ORDER BY id DESC LIMIT 100", (oid,))

    if cmd == "get_horeca_courier_settlement":
        today_s = date.today().isoformat()
        couriers = _rows(conn, "SELECT * FROM horeca_couriers WHERE company_id=? ORDER BY id ASC", (cid,))
        out = []
        for crow in couriers:
            cr_id = crow["id"]
            ords = _rows(
                conn,
                "SELECT * FROM horeca_orders WHERE company_id=? AND courier_id=? AND date(created_at)=?",
                (cid, cr_id, today_s),
            )
            delivered = [o for o in ords if o.get("delivery_status") == "DELIVERED"]
            active = [o for o in ords if o.get("delivery_status") in ("ASSIGNED", "PICKED_UP")]
            cash_t = round(sum(_f(o.get("grand_total")) for o in delivered if o.get("payment_expectation") == "CASH"), 2)
            card_t = round(sum(_f(o.get("grand_total")) for o in delivered if o.get("payment_expectation") == "CARD"), 2)
            online_t = round(sum(_f(o.get("grand_total")) for o in delivered if o.get("payment_expectation") not in ("CASH", "CARD")), 2)
            out.append(
                {
                    "courier_id": cr_id,
                    "courier_name": crow.get("name") or "",
                    "delivered_count": len(delivered),
                    "active_count": len(active),
                    "cash_collected": cash_t,
                    "card_collected": card_t,
                    "online_paid": online_t,
                    "total_turnover": round(cash_t + card_t + online_t, 2),
                }
            )
        return True, out

    if cmd in ("lookup_horeca_caller_id", "trigger_horeca_caller_id"):
        phone = str(args.get("phone") or "").strip()
        line = str(args.get("line") or "Hat 1").strip() or "Hat 1"
        digits = "".join(ch for ch in phone if ch.isdigit())[-10:]
        cust = None
        past_orders = []
        bal = 0.0
        if digits:
            cust = _one(
                conn,
                "SELECT id, title, phone, address FROM customers WHERE company_id=? AND replace(replace(replace(phone,' ',''),'-',''),'+','') LIKE ? LIMIT 1",
                (cid, f"%{digits}"),
            )
            past_orders = _rows(
                conn,
                "SELECT order_no, grand_total, delivery_address, delivery_note, created_at FROM horeca_orders WHERE company_id=? AND replace(replace(replace(customer_phone,' ',''),'-',''),'+','') LIKE ? ORDER BY id DESC LIMIT 10",
                (cid, f"%{digits}"),
            )
            if cust:
                brow = _one(
                    conn,
                    "SELECT COALESCE(SUM(CAST(debit AS REAL) - CAST(credit AS REAL)), 0) AS bal FROM customer_movements WHERE company_id=? AND customer_id=?",
                    (cid, cust["id"]),
                )
                bal = round(_f((brow or {}).get("bal")), 2)
        last_ord = past_orders[0] if past_orders else None
        last_summary = (
            f"{last_ord['order_no']} ({_f(last_ord.get('grand_total')):.2f} TL)"
            if last_ord
            else ""
        )
        return True, {
            "phone": phone,
            "line": line,
            "customer_id": cust["id"] if cust else None,
            "customer_name": cust["title"] if cust else "",
            "address": (cust["address"] if cust and cust.get("address") else (last_ord.get("delivery_address") if last_ord else "")) or "",
            "delivery_note": (last_ord.get("delivery_note") if last_ord else "") or "",
            "past_order_count": len(past_orders),
            "last_order_summary": last_summary,
            "balance": bal,
        }

    if cmd == "list_horeca_platform_configs":
        rows = _rows(
            conn,
            "SELECT platform, restaurant_id, api_key_enc, api_secret_enc, auto_accept, is_active, is_store_open, last_sync_at FROM horeca_platform_configs WHERE company_id=? ORDER BY platform ASC",
            (cid,),
        )
        out = []
        for r in rows:
            out.append(
                {
                    "platform": r.get("platform") or "",
                    "restaurant_id": r.get("restaurant_id") or "",
                    "has_api_key": bool(str(r.get("api_key_enc") or "").strip()),
                    "has_api_secret": bool(str(r.get("api_secret_enc") or "").strip()),
                    "auto_accept": bool(r.get("auto_accept")),
                    "is_active": bool(r.get("is_active")),
                    "is_store_open": bool(r.get("is_store_open", 1)),
                    "last_sync_at": r.get("last_sync_at"),
                }
            )
        return True, out

    if cmd == "list_horeca_sku_maps":
        rows = _rows(
            conn,
            """
            SELECT m.*, COALESCE(s.name, '') AS local_product_name
            FROM horeca_platform_sku_map m
            LEFT JOIN stocks s ON s.id = m.local_product_id
            WHERE m.company_id=?
            ORDER BY m.id DESC
            """,
            (cid,),
        )
        for r in rows:
            r["is_available"] = bool(r.get("is_available", 1))
        return True, rows

    if cmd == "list_horeca_webhook_logs":
        return True, _rows(
            conn,
            "SELECT * FROM horeca_platform_webhook_logs WHERE company_id=? ORDER BY id DESC LIMIT 100",
            (cid,),
        )

    if cmd == "list_horeca_printer_routes":
        rows = _rows(
            conn,
            """
            SELECT r.*, COALESCE(s.name, '') AS station_name
            FROM horeca_printer_routes r
            LEFT JOIN horeca_kitchen_stations s ON s.id = r.station_id
            WHERE r.company_id=?
            ORDER BY r.id ASC
            """,
            (cid,),
        )
        for r in rows:
            r["auto_cut"] = bool(r.get("auto_cut", 1))
            r["open_drawer"] = bool(r.get("open_drawer", 0))
        return True, rows

    if cmd == "list_horeca_print_queue":
        return True, _rows(
            conn,
            "SELECT * FROM horeca_print_queue WHERE company_id=? ORDER BY id DESC LIMIT 100",
            (cid,),
        )

    if cmd == "list_receipt_templates":
        rows = _rows(conn, "SELECT * FROM receipt_templates WHERE company_id=? ORDER BY id ASC", (cid,))
        for r in rows:
            r["auto_cut"] = bool(r.get("auto_cut", 1))
            r["open_drawer"] = bool(r.get("open_drawer", 0))
            r["is_default"] = bool(r.get("is_default", 0))
        return True, rows

    if cmd == "get_horeca_owner_dashboard":
        today_s = date.today().isoformat()
        closed_today = _rows(
            conn,
            "SELECT * FROM horeca_orders WHERE company_id=? AND status='CLOSED' AND date(COALESCE(closed_at, created_at))=?",
            (cid, today_s),
        )
        open_ords = _rows(
            conn,
            "SELECT * FROM horeca_orders WHERE company_id=? AND status IN ('OPEN','BILL_REQUESTED')",
            (cid,),
        )
        total_tables_row = _one(conn, "SELECT COUNT(*) AS c FROM horeca_tables WHERE company_id=?", (cid,))
        occ_tables_row = _one(conn, "SELECT COUNT(*) AS c FROM horeca_tables WHERE company_id=? AND status!='EMPTY'", (cid,))
        pq_row = _one(conn, "SELECT COUNT(*) AS c FROM horeca_print_queue WHERE company_id=? AND status!='SENT'", (cid,))

        daily_rev = round(sum(_f(o.get("grand_total")) for o in closed_today), 2)
        open_risk = round(sum(_f(o.get("grand_total")) for o in open_ords), 2)

        ch_map = {}
        for o in closed_today:
            ch = o.get("order_type") or "DINE_IN"
            ch_map.setdefault(ch, {"channel": ch, "order_count": 0, "revenue": 0.0, "total_amount": 0.0})
            ch_map[ch]["order_count"] += 1
            new_rev = round(ch_map[ch]["revenue"] + _f(o.get("grand_total")), 2)
            ch_map[ch]["revenue"] = new_rev
            ch_map[ch]["total_amount"] = new_rev

        hr_map = {}
        for o in closed_today:
            ts = o.get("closed_at") or o.get("created_at") or ""
            hr = f"{ts[11:13]}:00" if len(ts) >= 13 else "00:00"
            hr_map.setdefault(hr, {"hour_label": hr, "order_count": 0, "revenue": 0.0})
            hr_map[hr]["order_count"] += 1
            hr_map[hr]["revenue"] = round(hr_map[hr]["revenue"] + _f(o.get("grand_total")), 2)

        pays = _rows(
            conn,
            "SELECT method, SUM(CAST(amount AS REAL)) AS total FROM horeca_payments WHERE company_id=? AND date(created_at)=? GROUP BY method",
            (cid, today_s),
        )
        pay_map = {p["method"]: _f(p["total"]) for p in pays}

        anoms = _rows(
            conn,
            """
            SELECT i.id AS item_id, i.created_at, o.order_no, COALESCE(t.name, o.order_type) AS table_or_channel,
                   i.product_name, i.kds_status, i.is_complimentary,
                   i.cancelled_by, i.cancel_reason,
                   CAST(i.qty AS REAL) * CAST(i.unit_price AS REAL) AS amount
            FROM horeca_order_items i
            JOIN horeca_orders o ON o.id = i.order_id
            LEFT JOIN horeca_tables t ON t.id = o.table_id
            WHERE o.company_id=? AND date(i.created_at)=?
              AND (i.kds_status='CANCELLED' OR i.is_complimentary=1)
            ORDER BY i.id DESC LIMIT 50
            """,
            (cid, today_s),
        )
        radar_list = []
        cancel_cnt = 0
        cancel_total = 0.0
        comp_cnt = 0
        comp_total = 0.0
        for a in anoms:
            is_cancel = a.get("kds_status") == "CANCELLED"
            amt = round(_f(a.get("amount")), 2)
            if is_cancel:
                cancel_cnt += 1
                cancel_total = round(cancel_total + amt, 2)
            else:
                comp_cnt += 1
                comp_total = round(comp_total + amt, 2)
            radar_list.append(
                {
                    "item_id": a.get("item_id") or 0,
                    "order_no": a.get("order_no") or "",
                    "table_or_channel": a.get("table_or_channel") or "",
                    "kind": "CANCELLED" if is_cancel else "COMPLIMENTARY",
                    "product_name": a.get("product_name") or "",
                    "amount": amt,
                    "actor": a.get("cancelled_by") or "Personel",
                    "reason": a.get("cancel_reason") or ("İkram" if not is_cancel else ""),
                    "created_at": a.get("created_at") or "",
                }
            )

        return True, {
            "today_revenue": daily_rev,
            "open_tables_total": open_risk,
            "open_tables_count": _i((occ_tables_row or {}).get("c")),
            "total_tables_count": _i((total_tables_row or {}).get("c")),
            "closed_orders_today": len(closed_today),
            "active_orders_count": len(open_ords),
            "avg_prep_minutes": 0.0,
            "cancelled_total_today": cancel_total,
            "cancelled_count_today": cancel_cnt,
            "complimentary_total_today": comp_total,
            "complimentary_count_today": comp_cnt,
            "cash_total_today": round(pay_map.get("CASH", 0.0), 2),
            "card_total_today": round(pay_map.get("CARD", 0.0), 2),
            "online_total_today": round(pay_map.get("ONLINE_PLATFORM", 0.0), 2),
            "meal_card_total_today": round(pay_map.get("MEAL_CARD", 0.0), 2),
            "channel_breakdown": list(ch_map.values()),
            "hourly_traffic": sorted(hr_map.values(), key=lambda x: x["hour_label"]),
            "security_radar": radar_list,
            "courier_summary": [],
            "pending_print_queue_count": _i((pq_row or {}).get("c")),
            "daily_cost_total": 0.0,
            "daily_gross_profit": daily_rev,
            "profit_margin_pct": 100.0 if daily_rev > 0 else 0.0,
        }

    return False, None

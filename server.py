import json
import math
import os
import sqlite3
from datetime import datetime
from flask import Flask, jsonify, render_template, request
from google import genai

app = Flask(__name__)
DB_PATH = "saydaliyat.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def haversine_km(lat1, lon1, lat2, lon2):
    try:
        r = 6371.0
        p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
        dp = math.radians(float(lat2) - float(lat1))
        dl = math.radians(float(lon2) - float(lon1))
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)
    except Exception:
        return 1.5


def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT UNIQUE NOT NULL,
            area TEXT DEFAULT 'الفيوم',
            lat REAL DEFAULT 29.3084,
            lng REAL DEFAULT 30.8428
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS pharmacies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            commercial_reg TEXT NOT NULL,
            address TEXT NOT NULL,
            phone TEXT NOT NULL,
            email TEXT DEFAULT '',
            username TEXT UNIQUE NOT NULL,
            lat REAL DEFAULT 29.3100,
            lng REAL DEFAULT 30.8450,
            verified INTEGER DEFAULT 1,
            rating REAL DEFAULT 4.8,
            delivery_available INTEGER DEFAULT 1,
            delivery_fee REAL DEFAULT 20.0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS medicines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pharmacy_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            active_ingredient TEXT NOT NULL,
            barcode TEXT DEFAULT '',
            quantity INTEGER NOT NULL DEFAULT 0,
            price REAL NOT NULL DEFAULT 0,
            expiry_days INTEGER DEFAULT 180,
            daily_sales REAL DEFAULT 2.0,
            FOREIGN KEY (pharmacy_id) REFERENCES pharmacies(id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            customer_name TEXT NOT NULL,
            pharmacy_id INTEGER NOT NULL,
            delivery_type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'قيد التجهيز',
            total_price REAL NOT NULL DEFAULT 0,
            items_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            customer_name TEXT NOT NULL,
            medicine_name TEXT NOT NULL,
            active_ingredient TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'بانتظار التوفر',
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS prescriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            customer_name TEXT NOT NULL,
            notes TEXT NOT NULL,
            ai_summary TEXT NOT NULL,
            pharmacy_reply TEXT DEFAULT 'بانتظار مراجعة الصيدلي',
            created_at TEXT NOT NULL
        )
    """)

    # بيانات أولية واقعية لو قاعدة البيانات جديدة
    if cur.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        cur.execute(
            "INSERT INTO users (name, phone, area, lat, lng) VALUES (?, ?, ?, ?, ?)",
            ("جنى قطب", "01000000001", "الفيوم - وسط المدينة", 29.3084, 30.8428),
        )

    if cur.execute("SELECT COUNT(*) FROM pharmacies").fetchone()[0] == 0:
        pharmacies_seed = [
            ("صيدلية الشفاء الحديثة", "CR-88412", "شارع الجمهورية، الفيوم", "0842150011", "shifa@saydaliyat.eg", "shifa", 29.3110, 30.8440, 1, 4.9, 1, 15.0),
            ("صيدليات النيل المتكاملة", "CR-91204", "ميدان السواقي، الفيوم", "0842150022", "nile@saydaliyat.eg", "nile", 29.3055, 30.8390, 1, 4.7, 1, 20.0),
            ("صيدلية الحياة 24 ساعة", "CR-77319", "شارع النبوي المهندس، الفيوم", "0842150033", "hayat@saydaliyat.eg", "hayat", 29.3160, 30.8510, 1, 4.6, 0, 0.0),
        ]
        cur.executemany(
            """INSERT INTO pharmacies
               (name, commercial_reg, address, phone, email, username, lat, lng, verified, rating, delivery_available, delivery_fee)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            pharmacies_seed,
        )

    if cur.execute("SELECT COUNT(*) FROM medicines").fetchone()[0] == 0:
        meds_seed = [
            (1, "Panadol Advance 500mg", "Paracetamol", "6223001110011", 24, 45.0, 240, 6.0),
            (1, "Augmentin 1g Tablets", "Amoxicillin + Clavulanic Acid", "6223001110028", 5, 165.0, 28, 3.5),
            (1, "Nexium 40mg Capsules", "Esomeprazole", "6223001110035", 18, 190.0, 150, 4.0),
            (2, "Adol 500mg Tablets", "Paracetamol", "6223002220014", 35, 38.0, 300, 7.5),
            (2, "Hibiotic 1g Tablets", "Amoxicillin + Clavulanic Acid", "6223002220021", 12, 148.0, 190, 4.2),
            (2, "Concor 5mg Tablets", "Bisoprolol", "6223002220038", 0, 95.0, 210, 5.0),
            (3, "Panadol Extra", "Paracetamol + Caffeine", "6223003330017", 14, 52.0, 22, 5.5),
            (3, "Concor 5mg Tablets", "Bisoprolol", "6223003330024", 9, 92.0, 175, 4.8),
        ]
        cur.executemany(
            """INSERT INTO medicines
               (pharmacy_id, name, active_ingredient, barcode, quantity, price, expiry_days, daily_sales)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            meds_seed,
        )

    conn.commit()
    conn.close()


def call_gemini_or_fallback(prompt: str, fallback_text: str, api_key: str = ""):
    key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        return {"text": fallback_text, "engine": "Smart Local Engine"}
    try:
        client = genai.Client(api_key=key)
        for model_name in ["gemini-2.5-flash", "gemini-2.5-flash-lite"]:
            try:
                res = client.models.generate_content(model=model_name, contents=prompt)
                if getattr(res, "text", None):
                    return {"text": res.text.strip(), "engine": f"Gemini ({model_name})"}
            except Exception:
                continue
    except Exception:
        pass
    return {"text": fallback_text, "engine": "Smart Local Engine (Fallback)"}


@app.route("/")
def home():
    if os.path.exists("index.html"):
        with open("index.html", "r", encoding="utf-8") as f:
            return f.read()
    return render_template("index.html")


@app.get("/api/bootstrap")
def api_bootstrap():
    conn = get_conn()
    users = [dict(r) for r in conn.execute("SELECT * FROM users ORDER BY id DESC").fetchall()]
    pharmacies = [dict(r) for r in conn.execute("SELECT * FROM pharmacies ORDER BY id ASC").fetchall()]
    conn.close()
    return jsonify({"ok": True, "users": users, "pharmacies": pharmacies})


@app.post("/api/users/register")
def api_register_user():
    data = request.get_json(force=True) or {}
    name = (data.get("name") or "").strip()
    phone = (data.get("phone") or "").strip()
    area = (data.get("area") or "الفيوم").strip()
    if not name or not phone:
        return jsonify({"ok": False, "error": "الاسم ورقم الموبايل مطلوبان."}), 400

    conn = get_conn()
    existing = conn.execute("SELECT * FROM users WHERE phone = ?", (phone,)).fetchone()
    if existing:
        conn.close()
        return jsonify({"ok": True, "user": dict(existing), "existed": True})

    cur = conn.cursor()
    cur.execute(
        "INSERT INTO users (name, phone, area, lat, lng) VALUES (?, ?, ?, ?, ?)",
        (name, phone, area, 29.3084, 30.8428),
    )
    user_id = cur.lastrowid
    conn.commit()
    user = dict(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())
    conn.close()
    return jsonify({"ok": True, "user": user})


@app.post("/api/pharmacies/register")
def api_register_pharmacy():
    data = request.get_json(force=True) or {}
    existing_id = data.get("existing_pharmacy_id")
    conn = get_conn()

    if existing_id:
        ph = conn.execute("SELECT * FROM pharmacies WHERE id = ?", (int(existing_id),)).fetchone()
        conn.close()
        if not ph:
            return jsonify({"ok": False, "error": "الصيدلية غير موجودة."}), 404
        return jsonify({"ok": True, "pharmacy": dict(ph), "claimed": True})

    name = (data.get("name") or "").strip()
    commercial_reg = (data.get("commercial_reg") or "").strip()
    address = (data.get("address") or "").strip()
    phone = (data.get("phone") or "").strip()
    email = (data.get("email") or "").strip()
    username = (data.get("username") or "").strip()
    delivery_available = 1 if data.get("delivery_available", True) else 0
    delivery_fee = float(data.get("delivery_fee", 20.0) or 20.0)

    if not name or not commercial_reg or not address or not phone or not username:
        conn.close()
        return jsonify({"ok": False, "error": "يرجى استكمال بيانات الصيدلية والسجل التجاري والعنوان."}), 400

    if conn.execute("SELECT id FROM pharmacies WHERE username = ?", (username,)).fetchone():
        conn.close()
        return jsonify({"ok": False, "error": "اسم المستخدم مستخدم بالفعل لصيدلية أخرى."}), 400

    cur = conn.cursor()
    cur.execute(
        """INSERT INTO pharmacies
           (name, commercial_reg, address, phone, email, username, lat, lng, verified, rating, delivery_available, delivery_fee)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (name, commercial_reg, address, phone, email, username, 29.3120, 30.8470, 1, 4.8, delivery_available, delivery_fee),
    )
    ph_id = cur.lastrowid
    conn.commit()
    ph = dict(conn.execute("SELECT * FROM pharmacies WHERE id = ?", (ph_id,)).fetchone())
    conn.close()
    return jsonify({"ok": True, "pharmacy": ph})


@app.get("/api/search")
def api_search():
    q = (request.args.get("q") or "").strip().lower()
    user_lat = float(request.args.get("lat", 29.3084) or 29.3084)
    user_lng = float(request.args.get("lng", 30.8428) or 30.8428)
    sort_by = request.args.get("sort", "smart")

    conn = get_conn()
    rows = conn.execute("""
        SELECT m.*, p.name AS pharmacy_name, p.address, p.phone, p.lat, p.lng,
               p.verified, p.rating, p.delivery_available, p.delivery_fee
        FROM medicines m
        JOIN pharmacies p ON p.id = m.pharmacy_id
    """).fetchall()
    conn.close()

    enriched = []
    matched_ingredients = set()
    for r in rows:
        item = dict(r)
        dist_km = haversine_km(user_lat, user_lng, item["lat"], item["lng"])
        eta_min = max(4, int(round(dist_km * 4.5)))
        item["distance_km"] = dist_km
        item["eta_min"] = eta_min

        name_match = not q or q in item["name"].lower()
        ing_match = bool(q) and q in item["active_ingredient"].lower()
        bar_match = bool(q) and q in (item["barcode"] or "").lower()

        if name_match or ing_match or bar_match:
            item["match_type"] = "direct"
            matched_ingredients.add(item["active_ingredient"].lower())
            enriched.append(item)

    # بدائل بنفس المادة الفعالة لو البحث محدد
    alternatives = []
    if q:
        for r in rows:
            item = dict(r)
            if item["active_ingredient"].lower() in matched_ingredients and q not in item["name"].lower():
                dist_km = haversine_km(user_lat, user_lng, item["lat"], item["lng"])
                item["distance_km"] = dist_km
                item["eta_min"] = max(4, int(round(dist_km * 4.5)))
                alternatives.append(item)

    if sort_by == "price":
        enriched.sort(key=lambda x: (x["quantity"] <= 0, x["price"]))
    elif sort_by == "distance":
        enriched.sort(key=lambda x: (x["quantity"] <= 0, x["distance_km"]))
    else:
        # ترتيب ذكي يوازن بين التوافر والقرب والسعر والتقييم
        enriched.sort(
            key=lambda x: (
                x["quantity"] <= 0,
                x["distance_km"] * 0.45 + (x["price"] / 100.0) * 0.35 - (x["rating"] * 0.2),
            )
        )

    return jsonify({"ok": True, "results": enriched, "alternatives": alternatives})


@app.get("/api/pharmacy/<int:pharmacy_id>/inventory")
def api_pharmacy_inventory(pharmacy_id):
    conn = get_conn()
    ph = conn.execute("SELECT * FROM pharmacies WHERE id = ?", (pharmacy_id,)).fetchone()
    if not ph:
        conn.close()
        return jsonify({"ok": False, "error": "الصيدلية غير موجودة."}), 404

    meds = [dict(r) for r in conn.execute("SELECT * FROM medicines WHERE pharmacy_id = ? ORDER BY id DESC", (pharmacy_id,)).fetchall()]
    orders = [dict(r) for r in conn.execute("SELECT * FROM orders WHERE pharmacy_id = ? ORDER BY id DESC", (pharmacy_id,)).fetchall()]
    prescriptions = [dict(r) for r in conn.execute("SELECT * FROM prescriptions ORDER BY id DESC").fetchall()]
    conn.close()

    # تنبؤات ذكية بالنواقص والهالك
    forecasts = []
    for m in meds:
        days_left = round(m["quantity"] / max(0.5, float(m["daily_sales"] or 2.0)), 1)
        if m["quantity"] == 0:
            forecasts.append({"type": "out", "msg": f"نفد المخزون تماماً من {m['name']} — يلزم توريد عاجل."})
        elif days_left <= 4:
            forecasts.append({"type": "low", "msg": f"{m['name']}: يكفي لحوالي {days_left} أيام فقط بمعدل البيع الحالي."})
        if m["expiry_days"] <= 30:
            forecasts.append({"type": "exp", "msg": f"{m['name']}: متبقي {m['expiry_days']} يوم على الصلاحية — فعّل أولوية الصرف FEFO."})

    return jsonify({
        "ok": True,
        "pharmacy": dict(ph),
        "medicines": meds,
        "orders": orders,
        "prescriptions": prescriptions,
        "forecasts": forecasts,
    })


@app.post("/api/medicines/upsert")
def api_upsert_medicine():
    data = request.get_json(force=True) or {}
    pharmacy_id = int(data.get("pharmacy_id", 1))
    name = (data.get("name") or "").strip()
    active_ingredient = (data.get("active_ingredient") or "General").strip()
    barcode = (data.get("barcode") or "").strip()
    quantity = int(data.get("quantity", 0) or 0)
    price = float(data.get("price", 0) or 0)
    expiry_days = int(data.get("expiry_days", 180) or 180)

    if not name:
        return jsonify({"ok": False, "error": "اسم الدواء مطلوب."}), 400

    conn = get_conn()
    cur = conn.cursor()
    existing = cur.execute(
        "SELECT * FROM medicines WHERE pharmacy_id = ? AND LOWER(name) = LOWER(?)",
        (pharmacy_id, name),
    ).fetchone()

    if existing:
        new_qty = existing["quantity"] + quantity
        cur.execute(
            """UPDATE medicines
               SET quantity = ?, price = ?, active_ingredient = ?, barcode = ?, expiry_days = ?
               WHERE id = ?""",
            (max(0, new_qty), price or existing["price"], active_ingredient, barcode or existing["barcode"], expiry_days, existing["id"]),
        )
        final_qty = max(0, new_qty)
    else:
        cur.execute(
            """INSERT INTO medicines
               (pharmacy_id, name, active_ingredient, barcode, quantity, price, expiry_days, daily_sales)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (pharmacy_id, name, active_ingredient, barcode, max(0, quantity), price, expiry_days, 3.0),
        )
        final_qty = max(0, quantity)

    # تحديث تنبيهات التوفر لو الكمية أصبحت أكبر من 0
    if final_qty > 0:
        cur.execute(
            """UPDATE stock_alerts
               SET status = 'متوفر الآن في الصيدلية!'
               WHERE LOWER(medicine_name) LIKE LOWER(?) AND status = 'بانتظار التوفر'""",
            (f"%{name}%",),
        )

    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.post("/api/pos/sale")
def api_pos_sale():
    """خصم تلقائي من المخزون عند أي عملية بيع على جهاز الباركود / نقطة البيع"""
    data = request.get_json(force=True) or {}
    pharmacy_id = int(data.get("pharmacy_id", 1))
    query_val = (data.get("query") or "").strip().lower()
    sold_qty = int(data.get("sold_qty", 1) or 1)

    if not query_val or sold_qty <= 0:
        return jsonify({"ok": False, "error": "أدخل كود الباركود أو اسم الدواء وكمية صحيحة."}), 400

    conn = get_conn()
    med = conn.execute(
        """SELECT * FROM medicines
           WHERE pharmacy_id = ? AND (LOWER(barcode) = ? OR LOWER(name) LIKE ?)""",
        (pharmacy_id, query_val, f"%{query_val}%"),
    ).fetchone()

    if not med:
        conn.close()
        return jsonify({"ok": False, "error": "لم يتم العثور على الصنف في مخزون هذه الصيدلية."}), 404

    if med["quantity"] < sold_qty:
        conn.close()
        return jsonify({"ok": False, "error": f"الكمية المتاحة ({med['quantity']}) أقل من المطلوب بيعه ({sold_qty})."}), 400

    new_qty = med["quantity"] - sold_qty
    conn.execute("UPDATE medicines SET quantity = ? WHERE id = ?", (new_qty, med["id"]))
    conn.commit()
    conn.close()

    return jsonify({
        "ok": True,
        "medicine_name": med["name"],
        "sold_qty": sold_qty,
        "remaining_qty": new_qty,
    })


@app.post("/api/orders")
def api_create_order():
    data = request.get_json(force=True) or {}
    user_id = data.get("user_id")
    customer_name = (data.get("customer_name") or "مستخدم").strip()
    pharmacy_id = int(data.get("pharmacy_id", 1))
    delivery_type = data.get("delivery_type", "delivery")
    items = data.get("items") or []

    if not items:
        return jsonify({"ok": False, "error": "السلة فارغة."}), 400

    conn = get_conn()
    ph = conn.execute("SELECT * FROM pharmacies WHERE id = ?", (pharmacy_id,)).fetchone()
    if not ph:
        conn.close()
        return jsonify({"ok": False, "error": "الصيدلية غير موجودة."}), 404

    subtotal = 0.0
    for it in items:
        med_id = it.get("medicine_id")
        qty = int(it.get("qty", 1) or 1)
        price = float(it.get("price", 0) or 0)
        subtotal += qty * price
        if med_id:
            conn.execute(
                "UPDATE medicines SET quantity = MAX(0, quantity - ?) WHERE id = ?",
                (qty, int(med_id)),
            )

    delivery_fee = float(ph["delivery_fee"] or 0) if delivery_type == "delivery" else 0.0
    total = round(subtotal + delivery_fee, 2)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    cur = conn.cursor()
    cur.execute(
        """INSERT INTO orders
           (user_id, customer_name, pharmacy_id, delivery_type, status, total_price, items_json, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            user_id,
            customer_name,
            pharmacy_id,
            "توصيل للمنزل" if delivery_type == "delivery" else "استلام من الصيدلية",
            "تم استلام الطلب",
            total,
            json.dumps(items, ensure_ascii=False),
            now_str,
        ),
    )
    order_id = cur.lastrowid
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "order_id": order_id, "total": total})


@app.get("/api/orders")
def api_list_orders():
    conn = get_conn()
    orders = [
        dict(r)
        for r in conn.execute("""
            SELECT o.*, p.name AS pharmacy_name
            FROM orders o
            JOIN pharmacies p ON p.id = o.pharmacy_id
            ORDER BY o.id DESC
        """).fetchall()
    ]
    alerts = [dict(r) for r in conn.execute("SELECT * FROM stock_alerts ORDER BY id DESC").fetchall()]
    prescriptions = [dict(r) for r in conn.execute("SELECT * FROM prescriptions ORDER BY id DESC").fetchall()]
    conn.close()
    return jsonify({"ok": True, "orders": orders, "alerts": alerts, "prescriptions": prescriptions})


@app.post("/api/orders/<int:order_id>/status")
def api_update_order_status(order_id):
    data = request.get_json(force=True) or {}
    status = (data.get("status") or "جاهز").strip()
    conn = get_conn()
    conn.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.post("/api/alerts")
def api_create_alert():
    data = request.get_json(force=True) or {}
    user_id = data.get("user_id")
    customer_name = (data.get("customer_name") or "مستخدم").strip()
    medicine_name = (data.get("medicine_name") or "").strip()
    active_ingredient = (data.get("active_ingredient") or "").strip()
    if not medicine_name:
        return jsonify({"ok": False, "error": "اسم الدواء مطلوب."}), 400

    conn = get_conn()
    conn.execute(
        "INSERT INTO stock_alerts (user_id, customer_name, medicine_name, active_ingredient, status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, customer_name, medicine_name, active_ingredient, "بانتظار التوفر", datetime.now().strftime("%Y-%m-%d %H:%M")),
    )
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.post("/api/ai/prescription")
def api_ai_prescription():
    data = request.get_json(force=True) or {}
    user_id = data.get("user_id")
    customer_name = (data.get("customer_name") or "مستخدم").strip()
    notes = (data.get("notes") or "").strip()
    file_name = (data.get("file_name") or "").strip()
    api_key = (data.get("api_key") or "").strip()

    if not notes and not file_name:
        return jsonify({"ok": False, "error": "اكتب أسماء الأدوية أو ارفع صورة الروشتة."}), 400

    combined_input = f"ملف مرفق: {file_name}\nملاحظات/أدوية الروشتة: {notes}".strip()
    fallback = (
        f"• قراءة مبدئية للروشتة ({file_name or 'نص مباشر'}): تم رصد البنود المدخلة ({notes or 'ملف روشتة'}).\n"
        "• يُنصح بمطابقة الجرعات والمادة الفعالة مع الصيدلي المختص قبل الصرف.\n"
        "• يمكنك البحث عن كل صنف في تبويب البحث لمقارنة التوافر والسعر وأقرب صيدلية."
    )
    prompt = f"""
أنت مساعد صيدلي ذكي. لخّص بيانات الروشتة التالية في 3 نقاط مختصرة ومفيدة باللغة العربية، مع تنبيه واضح أن القرار النهائي للصيدلي والطبيب:
{combined_input}
"""
    ai_res = call_gemini_or_fallback(prompt, fallback, api_key)

    conn = get_conn()
    conn.execute(
        "INSERT INTO prescriptions (user_id, customer_name, notes, ai_summary, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_id, customer_name, combined_input, ai_res["text"], datetime.now().strftime("%Y-%m-%d %H:%M")),
    )
    conn.commit()
    conn.close()

    return jsonify({"ok": True, "summary": ai_res["text"], "engine": ai_res["engine"]})


@app.post("/api/prescriptions/<int:pres_id>/reply")
def api_reply_prescription(pres_id):
    data = request.get_json(force=True) or {}
    reply = (data.get("reply") or "متوفر لدينا ويمكن التوصيل أو الاستلام").strip()
    conn = get_conn()
    conn.execute("UPDATE prescriptions SET pharmacy_reply = ? WHERE id = ?", (reply, pres_id))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000, debug=True)
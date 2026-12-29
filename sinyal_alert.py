"""Alarm Sinyal_H4, Sinyal_H1, Sinyal_M5 XAUUSD ke HP lewat ntfy (jalan di GitHub Actions, laptop boleh mati).

Mesin hitung sama dengan indikator MT5 Sinyal_H4 / Sinyal_H1 / Sinyal_M5: ayunan ATR(84), tembusan, satu posisi
sekaligus, SL x ATR, TP 2R. Hanya candle yang sudah tutup. Data TwelveData XAU/USD, H4 disusun dari H1 (UTC).
Tanpa NTFY_TOPIC skrip hanya mencetak hasil. Hanya pustaka bawaan Python.
Pemakaian pribadi. Hanya memberi tahu, tidak membuka posisi. Hasil uji masa lalu bukan jaminan.
"""
import calendar
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

NATR, UMUR, BIAYA = 84, 600, 0.30
# detik candle, ayunan, tembus, SL, TP, celah maks (hari), candle terakhir yang masih diumumkan, prioritas ntfy
SET = {
    "H4": dict(tf=14400, ay=6.0, tb=1.272, sl=2.5, tp=2.0, celah=30, baru=2, pr="urgent"),
    "H1": dict(tf=3600, ay=6.0, tb=1.0, sl=2.5, tp=2.0, celah=12, baru=2, pr="high"),
    "M5": dict(tf=300, ay=10.0, tb=1.0, sl=9.0, tp=2.0, celah=12, baru=6, pr="default"),
}
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state_sinyal.json")
NY = ZoneInfo("America/New_York")


# ------------------------------------------------------------------ mesin hitung (salinan Hitung() di MQL5)
def hitung(rows, p):
    """rows = [(waktu, o, h, l, c)] candle tutup. Hasil: posisi [(j, arah, keluar, R)], ayunan hidup, atr."""
    n = len(rows)
    a0 = n - NATR
    while a0 > 0 and rows[a0 - 1 + NATR][0] - rows[a0 - 1][0] <= p["celah"] * 86400:
        a0 -= 1
    if n - a0 < 2 * NATR:
        return [], [], []
    O, H, L, C = ([r[k] for r in rows] for k in (1, 2, 3, 4))
    atr, kaki = [0.0] * n, []
    TR = [H[i] - L[i] if i == a0 else max(H[i], C[i - 1]) - min(L[i], C[i - 1]) for i in range(n)]
    jml, harga, d, hi, lo, ip = 0.0, 0.0, 0, a0 + NATR, a0 + NATR, -1
    for i in range(a0, n):
        jml += TR[i]
        if i - NATR >= a0:
            jml -= TR[i - NATR]
        atr[i] = jml / NATR
        if i <= a0 + NATR:
            continue
        if d >= 0 and H[i] > H[hi]:
            hi = i
        if d <= 0 and L[i] < L[lo]:
            lo = i
        if d >= 0 and hi < i and H[hi] - L[i] >= p["ay"] * atr[i]:
            if ip >= 0:
                kaki.append((harga, H[hi], 1, i))
            harga, ip, d, lo = H[hi], hi, -1, i
        elif d <= 0 and lo < i and H[i] - L[lo] >= p["ay"] * atr[i]:
            if ip >= 0:
                kaki.append((harga, L[lo], -1, i))
            harga, ip, d, hi = L[lo], lo, 1, i
    beli, jual, hidup = set(), set(), []
    for A, B, s, i in kaki:
        R, masih = abs(B - A), n < i + UMUR
        for j in range(i + 1, min(n, i + UMUR)):
            if ((L[j] if s > 0 else H[j]) - A) * s <= 0:
                masih = False
                break
            if ((H[j] if s > 0 else L[j]) - A) * s >= p["tb"] * R:
                masih = False
                (beli if s > 0 else jual).add(j)
                break
        if masih:
            hidup.append((s, A + s * p["tb"] * R, A))
    pos, bebas = [], a0
    for j in sorted(beli | jual):
        if j < bebas:
            continue
        s = -1 if j in jual else 1
        D, e, x, r = p["sl"] * atr[j], C[j], -1, 0.0
        sl, tp = e - s * D, e + s * p["tp"] * D
        for k in range(j + 1, n):
            if s * (O[k] - sl) <= 0:
                x, r = k, (s * (O[k] - e) - BIAYA) / D
            elif (L[k] <= sl) if s > 0 else (H[k] >= sl):
                x, r = k, -1 - BIAYA / D
            elif (H[k] >= tp) if s > 0 else (L[k] <= tp):
                x, r = k, p["tp"] - BIAYA / D
            if x >= 0:
                break
        pos.append((j, s, x, r))
        if x < 0:
            break
        bebas = max(x, j + 1)
    return pos, hidup, atr


# ------------------------------------------------------------------ data
def jumat_agung(y):
    a, b, c = y % 19, y // 100, y % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    q = h + k - 7 * m + 114
    return date(y, q // 31, q % 31 + 1) - timedelta(2)


def buka(t):
    """Pasar emas buka? Tutup 17-18 New York tiap hari, Jumat 17 s/d Minggu 18, Natal, Tahun Baru, Jumat Agung."""
    w = datetime.fromtimestamp(t, NY)
    sesi = (w.replace(tzinfo=None) + timedelta(hours=6)).date()      # sesi baru mulai pukul 18 New York
    if (sesi.month, sesi.day) in ((12, 25), (1, 1)) or sesi == jumat_agung(sesi.year):
        return False
    if (w.month, w.day) == (12, 24) and w.hour >= 14:
        return False
    if w.hour == 17 or w.weekday() == 5:
        return False
    return not ((w.weekday() == 4 and w.hour >= 17) or (w.weekday() == 6 and w.hour < 18))


def saring(rows):
    """Buang candle saat pasar tutup dan candle datar (harga palsu akhir pekan / libur)."""
    return [r for r in rows if buka(r[0]) and r[2] > r[3]]


def twelve(key, interval, akhir=None):
    q = dict(symbol="XAU/USD", interval=interval, outputsize=5000, timezone="UTC", apikey=key)
    if akhir:
        q["end_date"] = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(akhir))
    req = urllib.request.Request("https://api.twelvedata.com/time_series?" + urllib.parse.urlencode(q),
                                 headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.load(r)
    except Exception as e:                       # jangan pernah mencetak URL: berisi API key
        raise RuntimeError("TwelveData tidak bisa dihubungi: " + type(e).__name__) from None
    if "values" not in d:
        raise RuntimeError("TwelveData: " + str(d.get("message", "tanpa data")).replace(key, "***")[:160])
    out = {}
    for v in d["values"]:
        t = calendar.timegm(time.strptime(v["datetime"], "%Y-%m-%d %H:%M:%S"))
        out[t] = (t, float(v["open"]), float(v["high"]), float(v["low"]), float(v["close"]))
    return [out[t] for t in sorted(out)]


def ambil(key, tf, now, coba=3, jeda=10):
    """Candle M5 atau H1; diulang bila candle yang baru tutup belum masuk."""
    harap = int(now // tf) * tf - tf
    for i in range(coba):
        rows = twelve(key, "5min" if tf == 300 else "1h")
        if rows[-1][0] >= harap or not buka(harap) or i == coba - 1:
            break
        print("Candle terakhir belum masuk, ulang", jeda, "detik lagi")
        time.sleep(jeda)
    if tf == 3600:                               # H4 butuh riwayat lebih panjang
        lama = twelve(key, "1h", rows[0][0] - 3600)
        rows = [r for r in lama if r[0] < rows[0][0]] + rows
    if buka(harap) and rows[-1][0] < harap - 2 * tf:
        raise RuntimeError("data tertinggal")
    return saring(rows)


def susun(rows, tf):
    out = []
    for t, o, h, l, c in rows:
        b = t - t % tf
        if out and out[-1][0] == b:
            q = out[-1]
            out[-1] = (b, q[1], max(q[2], h), min(q[3], l), c)
        else:
            out.append((b, o, h, l, c))
    return out


# ------------------------------------------------------------------ pesan
def angka(x, k=2):
    return f"{x:,.{k}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def wib(t):
    return time.strftime("%d-%m %H:%M", time.gmtime(t + 7 * 3600))


def kejadian(nama, rows, p, st, kini, now):
    """Pesan baru untuk satu jangka waktu. st = catatan yang sudah dikirim (diubah di sini)."""
    pos, hidup, atr = hitung(rows, p)
    n, out = len(rows), []
    catatan = " | M5 rugi di uji 2017-2025, untuk latihan" if nama == "M5" else ""
    for j, s, x, r in pos[-3:]:
        t, e, D = rows[j][0], rows[j][4], p["sl"] * atr[j]
        arah = "BUY" if s > 0 else "SELL"
        lama = st.get("s_arah") == s and abs(t - st.get("s_t", 0)) <= 3 * p["tf"]   # candle direvisi sumber data
        if j >= n - p["baru"] and t > st.get("s_t", 0) and not lama:
            st.update(s_t=t, s_arah=s)
            telat = (now - t - p["tf"]) / 60
            msg = (f"{arah} di {angka(e)} | SL {angka(e - s * D)} | TP {angka(e + s * p['tp'] * D)} | "
                   f"0,01 lot = {D:.0f} USC | candle tutup {wib(t + p['tf'])} WIB | harga kini {angka(kini)}")
            if telat > 15:
                msg += f" | TERLAMBAT {telat:.0f} menit, cek harga dulu"
            out.append((f"XAUUSD {nama} {arah}", msg + catatan + " | cocokkan dengan panel MT5", s, p["pr"]))
        if x >= n - p["baru"] and rows[x][0] > st.get("x_t", 0) and st.get("s_t") and abs(st["s_t"] - t) <= 3 * p["tf"]:
            st["x_t"] = rows[x][0]
            out.append((f"XAUUSD {nama} selesai", f"Sinyal {arah} {angka(e)} selesai, {'TP' if r > 0 else 'SL'} "
                        f"tersentuh ({angka(r)}R)", 1 if r > 0 else -1, "default"))
    if pos and pos[-1][2] < 0:
        j, s = pos[-1][:2]
        D = p["sl"] * atr[j]
        ket = (f"{nama}: {'BUY' if s > 0 else 'SELL'} berjalan dari {angka(rows[j][4])}, SL {angka(rows[j][4] - s * D)}, "
               f"TP {angka(rows[j][4] + s * p['tp'] * D)}")
        st.setdefault("s_t", rows[j][0])         # pemasangan pertama: ikuti posisi yang sudah berjalan
        st.setdefault("s_arah", s)
    else:
        b = min((x[1] for x in hidup if x[0] > 0), default=None)
        q = max((x[1] for x in hidup if x[0] < 0), default=None)
        ket = f"{nama}: menunggu, BUY {angka(b) if b else '-'}, SELL {angka(q) if q else '-'}"
    return out, ket


def kirim(topic, judul, isi, arah, pr):
    tag = {1: "chart_with_upwards_trend", -1: "chart_with_downwards_trend"}.get(arah, "white_check_mark")
    req = urllib.request.Request("https://ntfy.sh/" + urllib.parse.quote(topic), data=isi.encode("utf-8"),
                                 headers={"Title": judul, "Priority": pr, "Tags": tag})
    try:
        with urllib.request.urlopen(req, timeout=25):
            return
    except Exception as e:                       # nama topik rahasia, jangan tercetak
        raise RuntimeError("ntfy gagal: " + type(e).__name__) from None


def simpan(state):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, sort_keys=True)


def main():
    topic, key = os.getenv("NTFY_TOPIC", ""), os.getenv("TWELVEDATA_KEY", "")
    status = os.getenv("STATUS", "").lower() == "true"
    pakai = [x for x in os.getenv("SINYAL", "H4,H1,M5").replace(" ", "").split(",") if x in SET]
    if not key:
        sys.exit("Secret TWELVEDATA_KEY belum diisi")
    if not buka(time.time()) and not status:
        print("Pasar emas tutup")
        return
    if time.time() % 300 < 12:                   # beri waktu data candle terakhir masuk
        time.sleep(12 - time.time() % 300)
    state = {}
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            state = json.load(f)
    pertama = not state
    now = time.time()
    menit = now % 3600 / 60
    try:
        data = {}
        if "M5" in pakai:
            data["M5"] = ambil(key, 300, now)
        if ("H1" in pakai or "H4" in pakai) and (menit < 15 or status or pertama):
            data["H1"] = ambil(key, 3600, now)
            data["H4"] = susun(data["H1"], 14400)
    except RuntimeError as e:
        print("GAGAL:", e)
        if menit < 5 and int(now // 3600) % 4 == 0:   # beri tahu hanya di jam tutup H4, supaya tidak berisik
            if topic:
                kirim(topic, "Alarm sinyal: data gagal", f"{e}. Lihat panel Sinyal_H4 di MT5.", 0, "high")
            sys.exit(1)
        return
    ringkas = []
    for nama in pakai:
        if nama not in data:
            continue
        p = SET[nama]
        kini = data[nama][-1][4]
        rows = [r for r in data[nama] if r[0] + p["tf"] <= now]
        st = dict(state.get(nama, {}))
        pesan, ket = kejadian(nama, rows, p, st, kini, now)
        ringkas.append(ket)
        if status:                               # bahan pembanding dengan MT5, hanya saat tes manual
            pos, _, atr = hitung(rows, p)
            print("SINYAL", nama, [(rows[j][0], s, round(rows[j][4], 2), round(atr[j], 2)) for j, s, _, _ in pos[-40:]])
            print("ATR", nama, [(rows[j][0], round(atr[j], 2)) for j in range(len(rows) - 1, 200, -len(rows) // 25)])
        print(len(rows), "candle, terakhir", wib(rows[-1][0]), "WIB |", ket)
        for judul, isi, arah, pr in pesan:
            print(judul, "|", isi)
            if topic:
                kirim(topic, judul, isi, arah, pr)
        if topic and st != state.get(nama):
            state[nama] = st
            simpan(state)
    if topic and (status or pertama):
        kirim(topic, "Alarm sinyal XAUUSD aktif", "\n".join(ringkas), 0, "default")
    bulan = time.strftime("%Y-%m", time.gmtime(now))
    if topic and state.get("bulan") != bulan:    # GitHub mematikan jadwal bila repo diam 60 hari
        state["bulan"] = bulan
        simpan(state)


if __name__ == "__main__":
    main()

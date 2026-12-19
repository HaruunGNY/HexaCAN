"use strict";
/* Punto Evo CAN arayüzü: sunucudan (/api/akis) her 0,5 sn gelen anlık durumu çizer. */

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const durum = {
  son: null,
  sekme: "genel",
  izleyiciKanal: 1,
  izleyiciDur: false,
  bilgiGoster: false,
  grafikler: yukle("grafikler", ["0C", "06", "14", "05", "0B", "42"]),
  beyinImza: "",
  okunanOlay: 0,
};

function yukle(ad, varsayilan) {
  try { return JSON.parse(localStorage.getItem("punto_" + ad)) ?? varsayilan; } catch { return varsayilan; }
}
function sakla(ad, deger) {
  try { localStorage.setItem("punto_" + ad, JSON.stringify(deger)); } catch { /* özel pencere vb. */ }
}

async function gonder(yol, veri = {}) {
  try {
    await fetch(yol, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(veri) });
  } catch (e) { console.error(yol, e); }
}

/* ------------------------------------------------------------------ sekmeler */
$$("#sekmeler button").forEach((b) => b.addEventListener("click", () => sekmeAc(b.dataset.sekme)));
function sekmeAc(ad) {
  durum.sekme = ad;
  $$("#sekmeler button").forEach((b) => b.classList.toggle("secili", b.dataset.sekme === ad));
  $$(".sekme").forEach((s) => s.classList.toggle("secili", s.id === ad));
  if (ad === "olaylar" && durum.son) { durum.okunanOlay = durum.son.olaylar.length; olayRozeti(); }
  if (ad === "izleyici") izleyiciYenile();
  if (ad === "canli") grafikYenile();
  if (ad === "karisim") karisimGrafik();
  if (ad === "lpg") deneyYenile();
  sakla("sekme", ad);
}

/* ------------------------------------------------------------------ düğmeler */
$("#d-baglan").addEventListener("click", () => gonder("/api/baglan", { port: $("#port-sec").value }));
$("#d-demo").addEventListener("click", () => gonder("/api/baglan", { demo: true }));
$("#d-kes").addEventListener("click", () => gonder("/api/kes"));
$("#d-hat-bul").addEventListener("click", () => gonder("/api/hat_bul"));
$("#d-kayit").addEventListener("click", () => gonder("/api/kayit", { ac: !(durum.son && durum.son.kayit.acik) }));
$("#otomatik").addEventListener("change", (e) => gonder("/api/otomatik", { acik: e.target.checked }));
$("#bilgi-goster").addEventListener("change", (e) => { durum.bilgiGoster = e.target.checked; durum.beyinImza = ""; beyinCiz(); });
$("#port-sec").addEventListener("focus", portlariYukle);
$$("#izleyici-kanal button").forEach((b) => b.addEventListener("click", () => {
  durum.izleyiciKanal = Number(b.dataset.kanal);
  $$("#izleyici-kanal button").forEach((x) => x.classList.toggle("secili", x === b));
  izleyiciYenile();
}));
$("#izleyici-dur").addEventListener("click", (e) => {
  durum.izleyiciDur = !durum.izleyiciDur;
  e.target.textContent = durum.izleyiciDur ? "Devam" : "Duraklat";
});
$("#izleyici-suz").addEventListener("input", izleyiciYenile);

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-islem]");
  if (!b) return;
  const kanal = Number(b.dataset.kanal);
  if (b.dataset.islem === "mod") gonder("/api/mod", { kanal, mod: b.dataset.mod });
  if (b.dataset.islem === "tara") gonder("/api/tara", { kanal, tam: b.dataset.tam === "1" });
  if (b.dataset.islem === "dtc_sil") dtcSil(b.dataset);
});

async function dtcSil(v) {
  const soru = `${v.ad} (${v.adres}) beynindeki ${v.sayi} arıza kaydı silinecek.\n\n`
    + "Kod silmek arızayı düzeltmez: sebep sürüyorsa kod geri gelir. Motor kapalı, kontak açık olmalı.\n\nSilinsin mi?";
  if (!confirm(soru)) return;
  try {
    const r = await (await fetch("/api/dtc_sil", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ hat: v.hat, adres: v.adres.replace("0x", "") }) })).json();
    if (r.hata) alert("Silinmedi: " + r.hata);
  } catch { alert("Sunucuya ulaşılamadı"); }
}

async function portlariYukle() {
  try {
    const portlar = await (await fetch("/api/portlar")).json();
    const sec = $("#port-sec");
    const deger = sec.value;
    sec.innerHTML = '<option value="">Otomatik (COM23 / ilk FTDI)</option>' +
      portlar.map((p) => `<option value="${esc(p.port)}">${esc(p.port)} — ${esc(p.aciklama)}${p.ftdi ? " (FTDI)" : ""}</option>`).join("");
    sec.value = deger;
  } catch { /* sunucu kapalı */ }
}

/* ------------------------------------------------------------------ canlı akış */
function akisBaslat() {
  const es = new EventSource("/api/akis");
  es.onmessage = (e) => {
    durum.son = JSON.parse(e.data);
    $("#akis-durum").textContent = "sunucuya bağlı";
    hepsiniCiz();
  };
  es.onerror = () => { $("#akis-durum").textContent = "sunucu bağlantısı yok — sunucu.py çalışıyor mu?"; };
}

function hepsiniCiz() {
  const s = durum.son;
  $("#saat").textContent = s.zaman;
  baglantiCiz(s);
  hatKartlariCiz(s);
  oneCikanlarCiz(s);
  beyinCiz();
  canliCiz(s);
  karisimCiz(s);
  olaylarCiz(s);
}

/* ------------------------------------------------------------------ genel */
const BAGLANTI_ETIKET = { bagli: ["Bağlı", "iyi"], baglaniyor: ["Bağlanıyor…", "bilgi"], yok: ["Bağlı değil", ""], hata: ["Hata", "kotu"],
  koptu: ["USB koptu", "kotu"] };

function baglantiCiz(s) {
  const b = s.baglanti;
  const [ad, sinif] = BAGLANTI_ETIKET[b.durum] || [b.durum, ""];
  const e = $("#baglanti-durum");
  e.textContent = ad + (b.demo ? " · simülatör" : "");
  e.className = "etiket " + sinif;
  $("#baglanti-mesaj").textContent = [b.mesaj, b.port && `Port: ${b.port}`, b.surum && `Yazılım: ${b.surum}`].filter(Boolean).join(" · ");
  // Bağlıyken / bağlanırken "Bağlan" bağlantıyı kesip baştan kurar (~10 sn): yanlışlıkla basılmasın
  $("#d-baglan").disabled = $("#d-demo").disabled = b.durum === "bagli" || b.durum === "baglaniyor";
  $("#d-baglan").textContent = b.durum === "bagli" ? "Bağlı" : b.durum === "baglaniyor" ? "Bağlanıyor…" : "Bağlan";
  $("#d-kes").disabled = b.durum !== "bagli" && b.durum !== "koptu";   // kopukken yeniden denemeyi durdurmak için
  $("#d-hat-bul").disabled = b.durum !== "bagli";
  $("#d-kayit").disabled = b.durum !== "bagli";
  $("#d-kayit").textContent = s.kayit.acik ? "Kaydı durdur" : "Kaydı başlat";
  $("#kayit-bilgi").textContent = s.kayit.acik ? `Kaydediliyor: ${s.kayit.yol}` : "";
  $("#baglanti-ozet").innerHTML = s.kanallar.filter((k) => k.var).map((k) =>
    `<span class="etiket ${k.hat ? (k.mod === "teshis" ? "iyi" : "ana") : ""}">K${k.no}: ${esc(k.hat ? k.hat_ad : "hat yok")}${k.hat ? " · " + k.hiz + "/sn" : ""}</span>`
  ).join("") || `<span class="etiket ${BAGLANTI_ETIKET[b.durum]?.[1] || ""}">${esc(ad)}</span>`;
}

function modulRozetleri(m) {
  const r = [];
  if (m.dtc_okunamadi) r.push('<span class="etiket">kod okunamadı</span>');
  if (m.ozet.aktif) r.push(`<span class="etiket kotu">${m.ozet.aktif} aktif</span>`);
  if (m.ozet.bekleyen) r.push(`<span class="etiket dikkat">${m.ozet.bekleyen} bekleyen</span>`);
  if (m.ozet.kayitli) r.push(`<span class="etiket bilgi">${m.ozet.kayitli} kayıtlı</span>`);
  if (!m.dtc_okunamadi && !m.ozet.aktif && !m.ozet.bekleyen && !m.ozet.kayitli) r.push('<span class="etiket iyi">arıza yok</span>');
  return r.join(" ");
}

function hatKartlariCiz(s) {
  const kanalByHat = Object.fromEntries(s.kanallar.filter((k) => k.hat).map((k) => [k.hat, k]));
  const kartlar = Object.entries(s.hatlar).map(([hat, h]) => {
    const k = kanalByHat[hat];
    const canli = !!k;
    const tarama = k && k.tarama;
    const taraniyor = tarama && tarama.durum === "taranıyor";
    return `<div class="kart hat-kart">
      <div class="kart-bas"><h2>${esc(h.ad)}</h2><span class="soluk">${esc(h.pinler)} · ${h.kbps} kbit/s</span>
        <span class="etiket ${canli ? "iyi" : ""}" style="margin-left:auto">${canli ? `CANLI · kanal ${k.no}` : "bağlı değil"}</span></div>
      ${canli ? `
        <div class="dugmeler">
          <span class="soluk kucuk">Mod:</span>
          <button data-islem="mod" data-kanal="${k.no}" data-mod="dinleme" ${k.mod === "dinleme" ? 'class="ana"' : ""}>Sadece dinleme</button>
          <button data-islem="mod" data-kanal="${k.no}" data-mod="teshis" ${k.mod === "teshis" ? 'class="ana"' : ""}>Teşhis (korumalı)</button>
          <button data-islem="tara" data-kanal="${k.no}" data-tam="0" ${k.mod !== "teshis" || taraniyor ? "disabled" : ""}>Beyinleri oku</button>
          <button data-islem="tara" data-kanal="${k.no}" data-tam="1" ${k.mod !== "teshis" || taraniyor ? "disabled" : ""}>Tam tarama (255 adres)</button>
        </div>
        <div class="degerler">
          <div class="mini"><span>Mesaj / sn</span><b>${k.hiz}</b></div>
          <div class="mini"><span>Kimlik</span><b>${k.kimlik_sayisi}</b></div>
          <div class="mini"><span>Hata sayacı (alım / gönderim)</span><b>${k.rec ?? "–"} / ${k.tec ?? "–"}</b></div>
          <div class="mini"><span>Koruma devreye girdi</span><b style="color:${k.koruma ? "var(--kotu)" : "inherit"}">${k.koruma}</b></div>
        </div>
        ${k.mod === "dinleme" ? '<div class="kaynak-not">Sadece dinleniyor: hatta hiçbir şey gönderilmiyor. Beyinleri okumak için Teşhis\'e geç.</div>' : ""}
        ${tarama && tarama.durum !== "bekliyor" ? `<div class="soluk kucuk">Tarama: ${esc(tarama.durum)} (%${tarama.ilerleme})${tarama.bulunan.length ? " · bulunan: " + tarama.bulunan.map((a) => "0x" + a.toString(16).toUpperCase().padStart(2, "0")).join(", ") : ""}</div>
          <div class="ilerleme"><div style="width:${tarama.ilerleme}%"></div></div>` : ""}
      ` : `<div class="kaynak-not">Bu hat şu an bağlı değil. Aşağıdaki bilgiler son taramadan: ${esc(s.son_tarama_tarihi)}.
          Canlı görmek için adaptörün kanalını ${esc(h.pinler)} pinlerine bağla ve "Hatları yeniden bul"a bas.</div>`}
      <div class="modul-ozet">${h.moduller.map((m) => `<div class="modul-satir"><span class="adres">${m.adres}</span>
        <span class="ad">${esc(m.ad)}</span>${modulRozetleri(m)}</div>`).join("")}</div>
    </div>`;
  });
  $("#hat-kartlari").innerHTML = kartlar.join("");
}

function oneCikanlarCiz(s) {
  const bulgular = [];
  for (const [hat, h] of Object.entries(s.hatlar)) {
    for (const m of h.moduller) {
      for (const d of m.dtc) {
        if (d.seviye === "bilgi") continue;
        if (hat === "govde" && m.adres === "0x40" && s.hatlar.hizli.moduller.some((x) => x.adres === "0x40")) continue; // gövde beyni iki hatta
        const sinif = d.seviye === "aktif" ? "kotu" : d.seviye === "bekleyen" ? "dikkat" : "bilgi";
        bulgular.push({ sira: d.seviye === "aktif" ? 0 : d.seviye === "bekleyen" ? 1 : 2,
          html: `<div class="bulgu"><span class="kod">${esc(d.kod)}</span><div><b>${esc(m.ad)}</b> · ${esc(d.anlam)} · <i>${esc(d.tip)}</i>
            <span class="etiket ${sinif}">${esc(d.metin)}</span>${d.not ? `<div class="soluk kucuk">${esc(d.not)}</div>` : ""}</div></div>` });
      }
    }
  }
  for (const v of s.obd.veriler) {
    if (v.durum === "dikkat") bulgular.push({ sira: 1, html: `<div class="bulgu"><span class="kod">OBD ${v.pid}</span><div><b>${esc(v.ad)}</b>: ${v.deger} ${esc(v.birim)} (normal ${v.normal[0]}…${v.normal[1]})</div></div>` });
  }
  for (const k of s.kanallar) {
    if (k.koruma) bulgular.push({ sira: 0, html: `<div class="bulgu"><span class="kod">KORUMA</span><div>Kanal ${k.no} hatta hata gördü ve kendiliğinden dinlemeye döndü (${k.koruma} kez). Kabloları ve bağlantıyı kontrol et.</div></div>` });
  }
  for (const b of s.bulunamayanlar) {
    bulgular.push({ sira: 3, html: `<div class="bulgu"><span class="kod">YOK</span><div><b>${esc(b.ad)}</b> bulunamadı<div class="soluk kucuk">${esc(b.not)}</div></div></div>` });
  }
  bulgular.sort((a, b) => a.sira - b.sira);
  $("#one-cikanlar").innerHTML = bulgular.map((b) => b.html).join("") || '<p class="soluk">Kayda değer bir şey yok.</p>';
}

/* ------------------------------------------------------------------ beyinler */
function beyinCiz() {
  const s = durum.son;
  if (!s) return;
  const imza = JSON.stringify([s.hatlar, durum.bilgiGoster]);
  if (imza === durum.beyinImza) return;
  durum.beyinImza = imza;
  const html = Object.entries(s.hatlar).map(([hat, h]) => `
    <div class="hat-baslik"><h2>${esc(h.ad)}</h2><span class="soluk">${esc(h.pinler)}</span>
      <span class="etiket ${h.canli ? "iyi" : ""}">${h.canli ? "canlı okuma" : "son tarama: " + esc(s.son_tarama_tarihi)}</span></div>
    ${h.moduller.length ? h.moduller.map((m) => beyinKarti(m, hat)).join("") : '<div class="kart soluk">Henüz okunmadı. Teşhis modunda "Beyinleri oku"ya bas.</div>'}`);
  $("#beyin-listesi").innerHTML = html.join("");
  $("#bulunamayanlar").innerHTML = s.bulunamayanlar.map((b) => `<div class="bulgu"><span class="kod">YOK</span><div><b>${esc(b.ad)}</b><div class="soluk kucuk">${esc(b.not)}</div></div></div>`).join("");
}

const KESINLIK = { kesin: ["kesin", "iyi"], yuksek: ["çok yüksek", "iyi"], muhtemel: ["büyük ihtimalle", "dikkat"], yeni: ["YENİ", "kotu"] };

function beyinKarti(m, hat) {
  const [kAd, kSinif] = KESINLIK[m.kesinlik] || [m.kesinlik, ""];
  const dtc = m.dtc.filter((d) => durum.bilgiGoster || d.seviye !== "bilgi");
  const gizli = m.dtc.length - dtc.length;
  return `<div class="kart beyin">
    <div class="kart-bas"><span class="etiket ana">${m.adres}</span><h3>${esc(m.ad)}</h3>
      <span class="etiket ${kSinif}" title="tanımlama kesinliği">${esc(kAd)}</span>
      <span class="soluk kucuk">${esc(m.detay)}</span>
      <span style="margin-left:auto" class="soluk kucuk">${m.kaynak === "canli" ? "okundu " : "son tarama "}${esc(m.zaman)}</span></div>
    <div class="ikili">
      <table class="kimlik-tablo">${m.kimlik.map((k) => `<tr><td>${esc(k.alan)}</td><td>${esc(k.deger)}</td></tr>`).join("") || '<tr><td colspan="2" class="soluk">kimlik okunamadı</td></tr>'}</table>
      <div>
        <div class="kart-bas"><b>Hata kodları</b> ${modulRozetleri(m)}${gizli ? `<span class="soluk kucuk">+${gizli} "test tamamlanmadı" kaydı gizli</span>` : ""}
          ${m.kaynak === "canli" && m.dtc.length ? `<button style="margin-left:auto" data-islem="dtc_sil" data-hat="${hat}" data-adres="${m.adres}"
            data-ad="${esc(m.ad)}" data-sayi="${m.dtc.length}" ${m.silme?.durum === "siliniyor" ? "disabled" : ""}>${m.silme?.durum === "siliniyor" ? "Siliniyor…" : "Kodları sil"}</button>` : ""}</div>
        ${m.silme?.durum === "bitti" ? `<div class="kaynak-not ${m.silme.tamam ? "canli" : ""}">${esc(m.silme.zaman)} silme: ${esc(m.silme.mesaj)}</div>` : ""}
        ${dtc.length ? `<table class="dtc-tablo"><thead><tr><th>Kod</th><th>Anlamı</th><th>Arıza tipi</th><th>Durum</th></tr></thead><tbody>
          ${dtc.map((d) => `<tr><td class="kod">${esc(d.kod)}</td><td>${esc(d.anlam)}${d.kaynak === "cikarim" ? ' <span class="etiket dikkat" title="kod listesinden çıkarım">çıkarım</span>' : ""}${d.not ? `<div class="not">${esc(d.not)}</div>` : ""}</td>
            <td>${esc(d.tip)}</td><td><span class="etiket ${d.seviye === "aktif" ? "kotu" : d.seviye === "bekleyen" ? "dikkat" : d.seviye === "kayitli" ? "bilgi" : ""}">${esc(d.metin)}</span></td></tr>`).join("")}
          </tbody></table>` : `<p class="soluk">${m.dtc_okunamadi ? "Hata kodları okunamadı." : "Kayıtlı arıza yok."}</p>`}
      </div>
    </div>
  </div>`;
}

/* ------------------------------------------------------------------ canlı veri */
function canliCiz(s) {
  const o = s.obd;
  const uyari = $("#canli-uyari");
  if (!o.veriler.length) {
    uyari.classList.remove("gizli");
    uyari.textContent = "Motor beyni verileri hızlı hattan (OBD 6/14) gelir: adaptörün o hatta takılı ve Teşhis modunda olması gerekir. "
      + "Bağlanınca beyin taraması bitince veriler otomatik başlar.";
  } else {
    uyari.classList.add("gizli");
  }
  $("#yakit-sistemi").textContent = o.yakit ? "Yakıt sistemi: " + o.yakit : "";
  $("#canli-kutular").innerHTML = o.veriler.map((v) => `<div class="kutu ${v.durum === "dikkat" ? "dikkat" : ""} ${durum.grafikler.includes(v.pid) ? "secili" : ""}" data-pid="${v.pid}">
      <span class="grup">${esc(v.grup)}</span><div class="ad">${esc(v.ad)}</div>
      <div><span class="deger">${v.deger ?? "–"}</span><span class="birim">${esc(v.birim)}</span></div>
      <div class="alt">${v.normal ? `normal ${v.normal[0]}…${v.normal[1]}` : "&nbsp;"}${v.yas != null && v.yas > 5 ? ` · ${v.yas} sn önce` : ""}</div></div>`).join("");
}

$("#canli-kutular").addEventListener("click", (e) => {
  const k = e.target.closest(".kutu");
  if (!k) return;
  const pid = k.dataset.pid;
  durum.grafikler = durum.grafikler.includes(pid) ? durum.grafikler.filter((p) => p !== pid) : [...durum.grafikler, pid];
  sakla("grafikler", durum.grafikler);
  k.classList.toggle("secili");
  grafikYenile();
});

async function grafikYenile() {
  if (durum.sekme !== "canli" || !durum.son) return;
  const veriler = Object.fromEntries(durum.son.obd.veriler.map((v) => [v.pid, v]));
  const secili = durum.grafikler.filter((p) => veriler[p]);
  const kap = $("#grafikler");
  const var_ = new Set($$("#grafikler .grafik").map((g) => g.dataset.pid));
  if (secili.length !== var_.size || secili.some((p) => !var_.has(p))) {
    kap.innerHTML = secili.map((p) => `<div class="grafik" data-pid="${p}"><div class="kart-bas"><b>${esc(veriler[p].ad)}</b>
      <span class="soluk kucuk">${esc(veriler[p].birim)}</span><span class="soluk kucuk" data-son style="margin-left:auto"></span></div><canvas></canvas></div>`).join("")
      || '<p class="soluk">Grafik seçilmedi.</p>';
  }
  for (const p of secili) {
    try {
      const nokta = await (await fetch(`/api/gecmis?pid=${p}&sn=120`)).json();
      const g = kap.querySelector(`.grafik[data-pid="${p}"]`);
      if (g) grafikCiz(g.querySelector("canvas"), nokta, veriler[p].normal);
    } catch { /* sunucu yok */ }
  }
}

function renk(ad) { return getComputedStyle(document.documentElement).getPropertyValue(ad).trim(); }

function grafikCiz(cv, nokta, normal) {
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight;
  cv.width = w * dpr; cv.height = h * dpr;
  const c = cv.getContext("2d");
  c.scale(dpr, dpr);
  c.clearRect(0, 0, w, h);
  const sol = 44, alt = 18, ust = 6, sag = 8;
  if (!nokta.length) {
    c.fillStyle = renk("--soluk"); c.font = "12px sans-serif"; c.fillText("veri bekleniyor…", sol, h / 2); return;
  }
  // Eksen veriye göre; normal aralık sadece görünen kısmıyla gölgelenir (devir 600–6500 gibi geniş aralıklar
  // ekseni ezmesin)
  let min = Math.min(...nokta.map((n) => n[1])), max = Math.max(...nokta.map((n) => n[1]));
  if (max - min < 1e-6) { max += Math.max(1, Math.abs(max) * 0.05); min -= Math.max(1, Math.abs(min) * 0.05); }
  const pay = (max - min) * 0.12; min -= pay; max += pay;
  const x = (t) => sol + (w - sol - sag) * (1 + t / 120);
  const y = (v) => ust + (h - ust - alt) * (1 - (v - min) / (max - min));
  if (normal) {
    const ustY = y(Math.min(normal[1], max)), altY = y(Math.max(normal[0], min));
    if (altY > ustY) {
      c.fillStyle = renk("--iyi-acik");
      c.fillRect(sol, ustY, w - sol - sag, altY - ustY);
    }
  }
  c.strokeStyle = renk("--cizgi"); c.lineWidth = 1;
  c.fillStyle = renk("--soluk"); c.font = "11px sans-serif";
  for (let i = 0; i <= 3; i++) {
    const v = min + (max - min) * i / 3, yy = y(v);
    c.beginPath(); c.moveTo(sol, yy); c.lineTo(w - sag, yy); c.stroke();
    c.fillText(Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(2), 2, yy + 4);
  }
  c.fillText("-2 dk", sol, h - 4); c.fillText("şimdi", w - sag - 30, h - 4);
  c.strokeStyle = renk("--ana"); c.lineWidth = 1.6; c.beginPath();
  nokta.forEach((n, i) => (i ? c.lineTo(x(n[0]), y(n[1])) : c.moveTo(x(n[0]), y(n[1]))));
  c.stroke();
  const son = cv.parentElement.querySelector("[data-son]");
  if (son) son.textContent = "son: " + nokta[nokta.length - 1][1];
}

/* ------------------------------------------------------------------ karışım */
const sayi = (v, b = 0) => (v == null ? "–" : Number(v).toFixed(b).replace(".", ",").replace("-", "−"));
const yuzde = (v) => (v == null ? "–" : (v > 0 ? "+" : "") + sayi(v) + "%");
const HUKUM_ETIKET = { zengin: ["zengin", "dikkat"], fakir: ["fakir", "kotu"], normal: ["normal", "iyi"] };

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-karisim]");
  if (!b) return;
  if (b.dataset.karisim === "baglan") return gonder("/api/baglan", { port: "" });
  await gonder("/api/karisim", { islem: b.dataset.karisim, yakit: b.dataset.yakit, ad: b.dataset.ad });
});

function karisimUyari(s) {
  const b = s.baglanti;
  const kanal = s.kanallar.find((k) => k.hat === "hizli");
  if (b.durum === "koptu") return b.mesaj;
  if (b.durum === "baglaniyor") return "Adaptöre bağlanılıyor…";
  if (b.durum !== "bagli") return b.durum === "hata" ? b.mesaj : "Adaptör bağlı değil.";
  if (!kanal) return "Hızlı hat bulunamadı: adaptör OBD 6/14'e takılı mı, kontak açık mı?";
  if (kanal.mod !== "teshis") return "Hızlı hat sadece dinleme modunda: motor beyni okunamaz. Genel sekmesinden Teşhis'e geç.";
  if (kanal.tarama && kanal.tarama.durum === "taranıyor") return `Beyinler okunuyor (%${kanal.tarama.ilerleme}). Canlı veri birazdan başlar.`;
  return "";
}

function karisimCiz(s) {
  const k = s.karisim;
  const uyari = karisimUyari(s);
  $("#k-uyari").classList.toggle("gizli", !uyari);
  $("#k-uyari-metin").textContent = uyari;
  $("#k-baglan").classList.toggle("gizli", s.baglanti.durum === "bagli" || s.baglanti.durum === "baglaniyor");

  const h = k.hukum;
  $("#k-hukum").className = "kart hukum " + h.durum;
  $("#k-baslik").textContent = h.baslik;
  $("#k-yuzde").textContent = h.ort != null ? yuzde(h.ort) : "";
  $("#k-aciklama").textContent = h.aciklama;
  $$("#k-yakit button").forEach((x) => x.classList.toggle("secili", x.dataset.yakit === k.yakit));

  const isaret = $("#k-isaret");
  isaret.classList.toggle("gizli", h.ort == null);
  if (h.ort != null) isaret.style.left = (Math.max(-40, Math.min(40, h.ort)) + 40) / 80 * 100 + "%";

  const son = k.son || {};
  const taze = k.yas != null && k.yas <= 3;
  const g = (v) => (taze ? v : null);
  $("#k-stft").textContent = sayi(g(son.stft));
  $("#k-o2").textContent = sayi(g(son.o2), 2);
  $("#k-devir").textContent = sayi(g(son.devir));
  $("#k-map").textContent = sayi(g(son.map));
  $("#k-su").textContent = sayi(g(son.su));
  $("#k-yuk").textContent = sayi(g(son.yuk));
  $("#k-ltft").textContent = sayi(g(son.ltft));
  $("#k-hiz").textContent = taze && son.hiz != null ? `hız ${son.hiz} km/s` : "\u00a0";
  $("#k-dongu").textContent = (taze && k.yakit_durum) || "–";
  const bolge = k.bolgeler.find((b) => b.kod === son.bolge);
  $("#k-bolge").textContent = taze && bolge ? bolge.ad : "\u00a0";
  $("#k-o2-alt").textContent = k.o2 ? `${sayi(k.o2.en_dusuk, 2)}…${sayi(k.o2.en_yuksek, 2)} V · ${sayi(k.o2.gecis, 1)} geçiş/sn` : "\u00a0";

  const hucre = (x) => {
    if (!x.n) return '<span class="soluk">ölçülmedi</span>';
    if (x.hukum === "bekliyor") return `<span class="soluk">${yuzde(x.ort)} · az veri (${x.n})</span>`;
    const [ad, sinif] = HUKUM_ETIKET[x.hukum];
    const aralik = x.dalgali ? ` · <span class="k-dalgali">değişken: ${yuzde(x.aralik[0])} … ${yuzde(x.aralik[1])}</span>` : "";
    return `<b>${yuzde(x.ort)}</b> <span class="etiket ${sinif}">${ad}</span> <span class="soluk kucuk">${x.n} örnek${aralik}</span>`;
  };
  $("#k-ref-bas").textContent = k.referans_etiket;
  $("#k-bolgeler").innerHTML = k.bolgeler.map((b) => `<tr class="${b.kod === son.bolge && taze ? "k-simdi" : ""}"><td>${esc(b.ad)}</td>
    <td>${hucre(b.lpg)}</td><td>${hucre(b.benzin)}</td><td>${b.fark == null ? "–" : yuzde(b.fark)}</td><td>${yuzde(b.referans)}</td></tr>`).join("");
  $("#k-ozet").textContent = `${k.gecerli} geçerli örnek · toplam ${k.toplam}`;
  $("#k-yorumlar").innerHTML = k.yorumlar.map((y) => `<li>${esc(y)}</li>`).join("") || '<li class="soluk">Henüz yeterli ölçüm yok. Rölantide bekle, sonra yola çık.</li>';
  $("#k-dosya").textContent = k.dosya ? "Kayıt: " + k.dosya : "";

  $("#k-demo").classList.toggle("gizli", !s.baglanti.demo);
  const liste = $("#k-senaryolar");
  if (s.baglanti.demo && !liste.children.length) {
    liste.innerHTML = Object.entries(k.senaryolar).map(([a, ad]) => `<button data-karisim="senaryo" data-ad="${a}">${esc(ad)}</button>`).join("");
  }
  $$("#k-senaryolar button").forEach((x) => x.classList.toggle("secili", x.dataset.ad === k.senaryo));
}

async function karisimGrafik() {
  if (durum.sekme !== "karisim") return;
  for (const [pid, normal] of [["06", [-10, 10]], ["14", null]]) {
    try {
      const nokta = await (await fetch(`/api/gecmis?pid=${pid}&sn=120`)).json();
      grafikCiz($(`#k-grafik-${pid} canvas`), nokta, normal);
    } catch { /* sunucu yok */ }
  }
}

/* ------------------------------------------------------------------ izleyici */
async function izleyiciYenile() {
  if (durum.sekme !== "izleyici" || durum.izleyiciDur) return;
  try {
    const v = await (await fetch(`/api/izleyici?kanal=${durum.izleyiciKanal}`)).json();
    const suz = $("#izleyici-suz").value.trim().toUpperCase();
    const satirlar = v.satirlar.filter((s) => !suz || s.kimlik.includes(suz) || (s.gonderen_ad || "").toUpperCase().includes(suz));
    $("#izleyici-bilgi").textContent = v.hat ? `${v.hat_ad} · ${v.satirlar.length} kimlik` : "Bu kanalda hat yok";
    $("#izleyici-govde").innerHTML = satirlar.map((s) => {
      const baytlar = s.veri ? s.veri.split(" ").map((b, i) => `<span class="b ${s.yeni[i] ? "yeni" : ""}">${b}</span>`).join(" ") : "";
      return `<tr class="${s.yas > 3 ? "eski" : ""}"><td>${s.kimlik}</td><td>${s.gonderen ? s.gonderen + (s.gonderen_ad ? " · " + esc(s.gonderen_ad) : "") : ""}</td>
        <td>${s.hz ?? ""}</td><td>${s.adet}</td><td>${baytlar}</td><td>${s.yas} sn</td></tr>`;
    }).join("") || '<tr><td colspan="6" class="soluk">Mesaj yok</td></tr>';
  } catch { /* sunucu yok */ }
}

/* ------------------------------------------------------------------ LPG / keşif */
durum.deney = null;
durum.beyin = yukle("beyin", "hizli:10");

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-deney]");
  if (!b) return;
  const veri = { islem: b.dataset.deney };
  if (b.dataset.etiket) veri.etiket = b.dataset.etiket;
  if (b.dataset.kanal) veri.kanal = Number(b.dataset.kanal);
  if (veri.islem === "tara") veri.adimlar = $$("#tarama-adimlar input:checked").map((x) => x.value);
  try {
    const r = await (await fetch("/api/deney", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(veri) })).json();
    if (r.hata) alert(r.hata);
  } catch { /* sunucu yok */ }
  deneyYenile();
});
$("#did-suz").addEventListener("input", didCiz);
$("#did-anlamli").addEventListener("change", didCiz);
$("#beyin-sec").addEventListener("click", (e) => {
  const b = e.target.closest("[data-beyin]");
  if (!b) return;
  durum.beyin = b.dataset.beyin;
  sakla("beyin", durum.beyin);
  didCiz();
});

async function deneyYenile() {
  if (durum.sekme !== "lpg") return;
  try {
    durum.deney = await (await fetch("/api/deney")).json();
  } catch { return; }
  deneyCiz();
}

const SURE = (sn) => (sn == null ? "" : sn >= 60 ? `~${Math.floor(sn / 60)} dk ${sn % 60} sn` : `~${sn} sn`);
const KESIN_ETIKET = { kesin: "iyi", muhtemel: "bilgi", tahmin: "dikkat" };

function deneyCiz() {
  const d = durum.deney;
  if (!d) return;
  // işaretli kayıt
  const k = d.kayit;
  const kd = $("#kayit-durum");
  kd.textContent = { kaydediliyor: `kaydediliyor · ${k.sure ?? 0} sn · ${k.cerceve} çerçeve`, analiz: "inceleniyor…",
    bitti: "bitti", bekliyor: "kapalı" }[k.durum] || k.durum;
  kd.className = "etiket " + (k.durum === "kaydediliyor" ? "kotu" : k.durum === "bitti" ? "iyi" : "");
  $$("[data-deney=isaret]").forEach((x) => (x.disabled = k.durum !== "kaydediliyor"));
  $("[data-deney=kayit_bitir]").disabled = k.durum !== "kaydediliyor";
  $("[data-deney=kayit_baslat]").disabled = k.durum === "kaydediliyor";
  $("#isaretler").textContent = k.isaretler.length ? "İşaretler: " + k.isaretler.map((i) => `${i.saat} ${i.etiket}`).join(" · ") : "";
  const an = d.analiz;
  $("#analiz").innerHTML = an ? Object.entries(an.etiketler).map(([e, s]) => `
    <h3 class="ust-bosluk">${esc(e)} (${s.isaret_sayisi} işaret)${s.isaret_sayisi < 3 ? ' <span class="etiket dikkat">en az 3 işaret önerilir</span>' : ""}</h3>
    ${s.adaylar.length ? `<div class="tablo-kap"><table class="izleyici-tablo"><thead><tr><th>Kaynak</th><th>Kimlik</th><th>Bayt</th><th>Güven</th><th>İsabet</th><th>Önce → sonra</th></tr></thead><tbody>
      ${s.adaylar.slice(0, 25).map((a) => `<tr><td>${esc(a.kaynak)}</td><td>${esc(a.kimlik)}</td><td>${a.bayt}</td><td>${a.guven}</td><td>${a.isabet}/${s.isaret_sayisi}</td>
        <td>${a.ornek.map((o) => `${o.once}→${o.sonra}`).join(" · ")}</td></tr>`).join("")}</tbody></table></div>`
      : '<p class="soluk">İşaretlerle birlikte değişen bir bayt bulunamadı.</p>'}`).join("") : "";
  // görüntüler
  const g = d.goruntu;
  const alinan = g.alinan || {};
  $("#goruntu-durum").textContent = Object.keys(alinan).length
    ? Object.entries(alinan).map(([e, z]) => `${e}: ${z}`).join(" · ") + (d.goruntu_dosyasi ? ` (${d.goruntu_dosyasi})` : "") : "henüz görüntü yok";
  $$("[data-deney=goruntu]").forEach((x) => {
    x.disabled = g.durum === "calisiyor";
    x.classList.toggle("ana", !!alinan[x.dataset.etiket]);
  });
  const il = $("#goruntu-ilerleme");
  il.classList.toggle("gizli", g.durum !== "calisiyor");
  il.firstElementChild.style.width = (g.ilerleme || 0) + "%";
  const kr = d.karsilastirma, gd = d.geri_donen;
  let html = "";
  if (gd) {
    html += `<h3 class="ust-bosluk">LPG'de değişip benzine dönünce geri gelenler (${gd.length})</h3>` + (gd.length
      ? `<div class="tablo-kap"><table class="izleyici-tablo"><thead><tr><th></th><th>Beyin</th><th>Adres</th><th>Bayt</th><th>Benzin</th><th>LPG</th><th>Benzin 2</th></tr></thead><tbody>
        ${gd.map((x) => `<tr><td>${x.kararli ? "★" : ""}</td><td>${esc(x.beyin)}</td><td>${esc(x.kimlik.split(":")[2])}</td><td>${x.bayt}</td><td>${x.a}</td><td>${x.b}</td><td>${x.c}</td></tr>`).join("")}</tbody></table></div>`
      : '<p class="soluk">Yok: LPG denemesinde değişip geri dönen bir değer bulunmadı.</p>');
  }
  if (kr) {
    const kararli = kr.filter((x) => x.kararli);
    html += `<h3 class="ust-bosluk">Benzin → LPG denemesi farkları (${kr.length} adres, ${kararli.length} kararlı)</h3>
      <div class="tablo-kap"><table class="izleyici-tablo"><thead><tr><th>Beyin</th><th>Adres</th><th>Bayt</th><th>Tür</th><th>Benzin</th><th>LPG</th></tr></thead><tbody>
      ${kr.slice(0, 80).flatMap((x) => x.baytlar.map((b) => `<tr class="${b.tur === "oynak" ? "eski" : ""}"><td>${esc(x.beyin)}</td><td>${esc(x.kimlik.split(":")[2])}</td>
        <td>${b.bayt}</td><td>${{ kararli: "★ kararlı", ayrik: "ayrık", oynak: "oynak" }[b.tur]}</td><td>${b.a}</td><td>${b.b}</td></tr>`)).join("")}</tbody></table></div>
      <p class="soluk kucuk">Kararlı: iki durumda da kendi içinde sabit ama farklı (en güçlü aday). Bütün beyinlerde 1008 / 1009 değişimi sayaç ve voltajdır, LPG ile ilgisi yok.</p>`;
  }
  $("#karsilastirma").innerHTML = html;
  // derin tarama
  $("#tarama-tarih").textContent = d.tarih ? "son tarama: " + d.tarih : "";
  $("#tarama-kanallar").innerHTML = d.kanallar.map((c) => {
    const i = c.is || {};
    const calisiyor = i.durum === "calisiyor";
    return `<div class="modul-satir"><span class="etiket ${c.hat ? "ana" : ""}">K${c.no}</span><span class="ad">${esc(c.hat || "hat yok")} · ${esc(c.mod)}</span>
      <span class="soluk kucuk">${calisiyor ? `adım ${esc(i.adim)}: ${i.ilerleme}/${i.toplam} ${SURE(i.kalan_sn)}` : esc(i.mesaj || i.durum || "")}</span>
      <button data-deney="tara" data-kanal="${c.no}" ${calisiyor || c.mod !== "teshis" ? "disabled" : ""}>Taramayı başlat</button>
      <button data-deney="dur" data-kanal="${c.no}" ${calisiyor ? "" : "disabled"}>Durdur</button></div>`;
  }).join("") || '<p class="soluk">Adaptör bağlı değil.</p>';
  const ad = $("#tarama-adimlar");
  if (!ad.children.length) ad.innerHTML = d.adimlar.map((a) => `<label class="anahtar"><input type="checkbox" value="${a.ad}" checked> <b>${a.ad}</b> ${esc(a.aciklama)}</label>`).join("");
  $("#bulgular").innerHTML = d.bulgular.slice(0, 40).map((b) => `<div class="olay ${b.onemli ? "uyari" : ""}"><span class="z">${esc(b.zaman)}</span><span class="m">K${b.kanal} ${esc(b.metin)}</span></div>`).join("")
    || '<p class="soluk kucuk">Bu oturumda yeni bulgu yok.</p>';
  // beyin seçici
  const secenek = [];
  for (const [hat, h] of Object.entries(d.hatlar)) for (const m of h.moduller) secenek.push([`${hat}:${m.adres}`, `${hat === "hizli" ? "H" : "G"} · ${m.ad} (${m.sayi})`]);
  const imza = secenek.map((x) => x[0]).join();
  if ($("#beyin-sec").dataset.imza !== imza) {
    $("#beyin-sec").dataset.imza = imza;
    $("#beyin-sec").innerHTML = secenek.map(([v, e]) => `<button data-beyin="${v}">${esc(e)}</button>`).join("");
  }
  $$("#beyin-sec button").forEach((x) => x.classList.toggle("secili", x.dataset.beyin === durum.beyin));
  didCiz();
}

function didCiz() {
  const d = durum.deney;
  if (!d) return;
  const [hat, adres] = durum.beyin.split(":");
  const m = (d.hatlar[hat]?.moduller || []).find((x) => x.adres === adres);
  const suz = $("#did-suz").value.trim().toLowerCase();
  const anlamli = $("#did-anlamli").checked;
  const satirlar = (m ? m.liste : []).filter((x) => (!anlamli || x.anlam) &&
    (!suz || [x.kimlik, x.anlam, x.deger, x.veri].join(" ").toLowerCase().includes(suz)));
  $("#did-govde").innerHTML = satirlar.map((x) => `<tr><td>${esc(x.kimlik)}</td>
    <td>${x.anlam ? `${esc(x.anlam)} <span class="etiket ${KESIN_ETIKET[x.kesinlik] || ""}">${esc(x.kesinlik)}</span>` : '<span class="soluk">bilinmiyor</span>'}</td>
    <td>${esc(x.deger)}</td><td class="ham">${esc(x.veri)}</td></tr>`).join("")
    || `<tr><td colspan="4" class="soluk">${m ? "Süzgece uyan adres yok" : "Bu beyin için tarama sonucu yok"}</td></tr>`;
}

/* ------------------------------------------------------------------ olaylar */
function olaylarCiz(s) {
  $("#olay-listesi").innerHTML = [...s.olaylar].reverse().map((o) =>
    `<div class="olay ${o.seviye}"><span class="z">${esc(o.zaman)}</span><span class="m">${esc(o.mesaj)}</span></div>`).join("")
    || '<p class="soluk">Olay yok.</p>';
  if (durum.sekme === "olaylar") durum.okunanOlay = s.olaylar.length;
  olayRozeti();
}
function olayRozeti() {
  const s = durum.son;
  const yeni = s ? s.olaylar.slice(durum.okunanOlay).filter((o) => o.seviye === "hata").length : 0;
  const r = $("#olay-sayi");
  r.textContent = yeni;
  r.classList.toggle("gizli", !yeni);
}

/* ------------------------------------------------------------------ başlat */
setInterval(izleyiciYenile, 500);
setInterval(grafikYenile, 1000);
setInterval(karisimGrafik, 1000);
setInterval(deneyYenile, 1000);
portlariYukle();
// Adreste ?sekme=karisim varsa o sekme açılır (bağlantı paylaşmak ve ekran görüntüsü için)
const sekmeAdi = () => {
  const h = new URLSearchParams(location.search).get("sekme");
  return h && document.getElementById(h)?.classList.contains("sekme") ? h : null;
};
sekmeAc(sekmeAdi() || yukle("sekme", "genel"));
akisBaslat();

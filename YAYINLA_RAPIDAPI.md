# RapidAPI Hub ($0) — 1-Tık OpenAPI Yayınlama Rehberi

Bu proje (`intel-rapidapi-hub`), zaten doğrulanmış 6 istihbarat motorunu tek bir FastAPI servisinde toplar ve **OpenAPI 3.0 (`openapi-rapidapi.json`)** ile RapidAPI Studio'ya **elle form doldurmadan 2 saniyede** aktarılır!

---

## Adım 1 — Render'da $0 Canlıya Çıkar (ABD Sunucusu — Polymarket + Kalshi Açık!)
1. [github.com/new](https://github.com/new) → `intel-rapidapi-hub` (boş repo) → push:
   ```powershell
   cd C:\Users\volongoto\.gemini\antigravity\scratch\intel-rapidapi-hub
   git remote add origin https://github.com/ahguldas-byte/intel-rapidapi-hub.git
   git push -u origin main
   ```
2. [dashboard.render.com](https://dashboard.render.com) → **New + → Blueprint** → `intel-rapidapi-hub` seç (**Region: Oregon/Ohio US**, Free $0 plan!).
   - İlk başta `RAPIDAPI_PROXY_SECRET` boş/geçici olabilir (RapidAPI'den alınca güncelleyeceğiz).
   - Canlı URL'in hazır olacak: `https://intel-rapidapi-hub.onrender.com`

---

## Adım 2 — RapidAPI Studio'da 1-Tıkla 6 Uç Noktayı Birden İçe Aktar ($0)
1. [rapidapi.com/studio](https://rapidapi.com/studio) → **Add API Project**:
   - **Name:** `MarketPulse & Arbitrage Intelligence API`
   - **Category:** `Data` (veya `Finance`)
   - **Short Description:** `Real-time Polymarket vs Kalshi arbitrage, Shopify & Chrome Web Store SaaS intel, Steam/App Store pain points & Football lineup shocks.`
   - **Import:** **OpenAPI** seç → `C:\Users\volongoto\.gemini\antigravity\scratch\intel-rapidapi-hub\openapi-rapidapi.json` dosyasını yükle! (6 uç nokta + tüm parametreler otomatik gelir!)
2. **Gateway → Base URL:** `https://intel-rapidapi-hub.onrender.com`
3. **Gateway → Firewall Settings → Threat Protection:** RapidAPI'nin verdiği **`X-RapidAPI-Proxy-Secret`** değerini kopyala → Render'da `intel-rapidapi-hub → Environment` içine `RAPIDAPI_PROXY_SECRET` olarak yapıştır & kaydet *(kimse RapidAPI'yi atlayıp ücretsiz çekemez!)*.
4. **Monetize → Plans (Önerilen Fiyatlama):**
   - **Basic (Free):** `30 req / month` (test eden geliştiriciler için)
   - **Pro ($19/month):** `1,500 req / month`
   - **Ultra ($49/month):** `7,500 req / month`
   - **Mega ($99/month):** `25,000 req / month`
5. **General → Make API Public** → CANLI!
